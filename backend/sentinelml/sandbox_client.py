"""Client for the sandbox runner: prepares a job folder, submits it and waits for the result.

The backend never loads user models or runs user code. It writes inputs to
<data>/sandbox_jobs/<job_id>/input, the runner executes them in an isolated container,
and the container writes results to <job_id>/output.
"""
from __future__ import annotations

import json
import logging
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

import requests

from sentinelml.errors import SandboxError
from sentinelml.secrets_store import SANDBOX_TOKEN, read_or_create_secret
from sentinelml.settings import Settings

log = logging.getLogger("sentinelml.sandbox")
POLL_INTERVAL_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 10
# Building a project image can take minutes before the job's own timeout starts.
BUILD_ALLOWANCE_SECONDS = 1800
TERMINAL_STATES = ("succeeded", "failed")
TOKEN_HEADER = "X-Sandbox-Token"


@dataclass
class SandboxJob:
    job_id: str
    directory: Path

    @property
    def input_dir(self) -> Path:
        return self.directory / "input"

    @property
    def output_dir(self) -> Path:
        return self.directory / "output"


class SandboxClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.base_url = settings.network.sandbox_runner_url
        self._token: Optional[str] = None

    @property
    def token(self) -> str:
        if self._token is None:
            self._token = read_or_create_secret(self.settings.secrets_dir, SANDBOX_TOKEN)
        return self._token

    def status(self) -> Dict[str, Any]:
        """{"available": bool, "detail": str}. Never raises."""
        if not self.settings.sandbox.enabled:
            return {"available": False, "detail": "Sandbox disabled (SENTINEL_SANDBOX_ENABLED=false)"}
        try:
            response = requests.get(f"{self.base_url}/health", headers={TOKEN_HEADER: self.token},
                                    timeout=REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
            body = response.json()
        except (requests.RequestException, ValueError) as error:
            return {"available": False, "detail": f"Sandbox runner unreachable at {self.base_url}: {error}"}
        return {"available": bool(body.get("docker_available")), "detail": body.get("detail", "")}

    def new_job(self, project_id: int, kind: str) -> SandboxJob:
        job_id = f"p{project_id}-{kind}-{uuid.uuid4().hex[:12]}"
        job = SandboxJob(job_id, self.settings.sandbox_jobs_dir / job_id)
        try:
            job.input_dir.mkdir(parents=True)
            job.output_dir.mkdir(parents=True)
        except OSError as error:
            raise SandboxError(f"Cannot create sandbox job folder {job.directory}: {error}") from error
        return job

    def run(self, job: SandboxJob, project_id: int, job_spec: Dict[str, Any], requirements: str, timeout_minutes: int) -> Dict[str, Any]:
        """Submit a prepared job and block until it finishes. Returns output/result.json; raises SandboxError on failure."""
        (job.input_dir / "job.json").write_text(json.dumps(job_spec), encoding="utf-8")
        timeout_seconds = timeout_minutes * 60
        submission = {
            "job_id": job.job_id, "project_id": project_id, "requirements": requirements,
            "timeout_seconds": timeout_seconds,
        }
        try:
            response = requests.post(f"{self.base_url}/jobs", json=submission, headers={TOKEN_HEADER: self.token},
                                     timeout=REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
        except requests.RequestException as error:
            raise SandboxError(f"Cannot submit sandbox job {job.job_id} to {self.base_url}: {error}") from error
        log.info("Submitted sandbox job %s (%s)", job.job_id, job_spec.get("kind"))
        final_state = self._wait(job.job_id, timeout_seconds + BUILD_ALLOWANCE_SECONDS)
        if final_state["state"] != "succeeded":
            raise SandboxError(f"Sandbox job {job.job_id} {final_state['state']}: {final_state.get('error') or 'no detail'}")
        result_path = job.output_dir / "result.json"
        try:
            return json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SandboxError(f"Sandbox job {job.job_id} finished without a readable {result_path.name}: {error}") from error

    def _wait(self, job_id: str, deadline_seconds: float) -> Dict[str, Any]:
        deadline = time.monotonic() + deadline_seconds
        consecutive_errors = 0
        while time.monotonic() < deadline:
            try:
                response = requests.get(f"{self.base_url}/jobs/{job_id}", headers={TOKEN_HEADER: self.token},
                                        timeout=REQUEST_TIMEOUT_SECONDS)
                if response.status_code == 404:
                    raise SandboxError(f"Sandbox runner lost job {job_id} (was the runner restarted?)")
                response.raise_for_status()
                state = response.json()
                consecutive_errors = 0
                if state.get("state") in TERMINAL_STATES:
                    return state
            except requests.RequestException as error:
                consecutive_errors += 1
                if consecutive_errors >= 15:
                    raise SandboxError(f"Sandbox runner stopped answering about job {job_id}: {error}") from error
            time.sleep(POLL_INTERVAL_SECONDS)
        raise SandboxError(f"Sandbox job {job_id} did not finish within {int(deadline_seconds)} seconds")

    def cleanup(self, job: SandboxJob) -> None:
        shutil.rmtree(job.directory, ignore_errors=True)
