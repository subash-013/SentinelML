"""Sandbox runner (decision D5): executes user code and model files in locked-down Docker containers.

Only this service talks to Docker; the API and monitoring workers never do. One job runs at a time.
Each job runs as a non-root user with no network, a read-only file system, all capabilities dropped,
CPU/memory/process limits and a timeout. Inputs are mounted read-only; only the output folder is writable.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import queue
import re
import shutil
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from sentinelml.secrets_store import SANDBOX_TOKEN, read_or_create_secret
from sentinelml.settings import Settings

log = logging.getLogger("sentinelml.sandbox_runner")
SANDBOX_SOURCE_DIR = Path(__file__).resolve().parent.parent / "sandbox"
METRICS_MODULE = Path(__file__).resolve().parent / "metrics.py"
SANDBOX_USER_ID = 10001
JOB_ID_PATTERN = re.compile(r"^p\d+-(reference|train)-[0-9a-f]{12}$")
LOG_TAIL_CHARACTERS = 4000
PROCESS_LIMIT = 512
TMPFS_SIZE = "1g"
FINISHED_JOBS_KEPT = 200


class JobSubmission(BaseModel):
    job_id: str = Field(pattern=JOB_ID_PATTERN.pattern)
    project_id: int = Field(ge=1)
    requirements: str = Field(default="", max_length=65536)
    timeout_seconds: int = Field(ge=10, le=86400)


@dataclass
class JobState:
    submission: JobSubmission
    state: str = "queued"
    error: Optional[str] = None
    submitted_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None

    def view(self) -> Dict[str, Any]:
        return {"job_id": self.submission.job_id, "state": self.state, "error": self.error}


class SandboxRunner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.sandbox = settings.sandbox
        self.jobs: Dict[str, JobState] = {}
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.Lock()
        self._docker_client = None
        self._base_image_ready = False
        self._worker = threading.Thread(target=self._work, name="sandbox-runner", daemon=True)

    def start(self) -> None:
        self._worker.start()
        available, detail = self.docker_status()
        log.log(logging.INFO if available else logging.WARNING, "Docker %s: %s",
                "available" if available else "unavailable", detail)

    # ----- docker -----
    def _docker(self):
        if self._docker_client is None:
            import docker

            self._docker_client = docker.from_env()
        return self._docker_client

    def docker_status(self) -> tuple[bool, str]:
        try:
            version = self._docker().version()
        except Exception as error:
            self._docker_client = None
            return False, f"Docker is not reachable: {error}"
        return True, f"Docker {version.get('Version', '?')}, mounts: {self.sandbox.mount_mode}"

    def _image_exists(self, tag: str) -> bool:
        import docker

        try:
            self._docker().images.get(tag)
            return True
        except docker.errors.ImageNotFound:
            return False

    def _build_image(self, tag: str, context_dir: Path) -> None:
        log.info("Building sandbox image %s", tag)
        try:
            self._docker().images.build(path=str(context_dir), tag=tag, rm=True, forcerm=True, pull=False)
        except Exception as error:
            build_log = getattr(error, "build_log", None) or []
            tail = "".join(str(entry.get("stream", entry.get("error", ""))) for entry in list(build_log)[-15:])
            raise RuntimeError(f"Building image {tag} failed: {error}\n{tail}") from error

    def ensure_base_image(self) -> str:
        tag = self.sandbox.base_image
        if self._base_image_ready or self._image_exists(tag):
            self._base_image_ready = True
            return tag
        with tempfile.TemporaryDirectory(prefix="sentinel-sandbox-base-") as context:
            context_dir = Path(context)
            for source in SANDBOX_SOURCE_DIR.iterdir():
                if source.is_file():
                    shutil.copy2(source, context_dir / source.name)
            shutil.copy2(METRICS_MODULE, context_dir / "metrics.py")
            self._build_image(tag, context_dir)
        self._base_image_ready = True
        return tag

    def ensure_project_image(self, project_id: int, requirements: str) -> str:
        base_image = self.ensure_base_image()
        if not requirements.strip():
            return base_image
        requirements_hash = hashlib.sha256(requirements.encode("utf-8")).hexdigest()[:12]
        tag = f"{self.settings.application.stack_name}-sandbox-project-{project_id}:{requirements_hash}"
        if self._image_exists(tag):
            return tag
        with tempfile.TemporaryDirectory(prefix="sentinel-sandbox-project-") as context:
            context_dir = Path(context)
            (context_dir / "requirements.txt").write_text(requirements, encoding="utf-8")
            (context_dir / "Dockerfile").write_text(
                f"FROM {base_image}\nUSER root\nCOPY requirements.txt /tmp/requirements.txt\n"
                "RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt\n",
                encoding="utf-8",
            )
            self._build_image(tag, context_dir)
        return tag

    # ----- jobs -----
    def queued_count(self) -> int:
        return self._queue.qsize()

    def submit(self, submission: JobSubmission) -> JobState:
        job_dir = self.settings.sandbox_jobs_dir / submission.job_id
        if not (job_dir / "input" / "job.json").is_file():
            raise HTTPException(status_code=422, detail=f"Job folder {job_dir} has no input/job.json")
        with self._lock:
            if submission.job_id in self.jobs:
                raise HTTPException(status_code=409, detail=f"Job {submission.job_id} was already submitted")
            state = JobState(submission)
            self.jobs[submission.job_id] = state
            self._forget_old_jobs()
        self._queue.put(submission.job_id)
        return state

    def _forget_old_jobs(self) -> None:
        finished = sorted((job for job in self.jobs.values() if job.finished_at), key=lambda job: job.finished_at)
        for job in finished[:-FINISHED_JOBS_KEPT]:
            self.jobs.pop(job.submission.job_id, None)

    def _work(self) -> None:
        while True:
            job_id = self._queue.get()
            state = self.jobs.get(job_id)
            if state is None:
                continue
            try:
                self._run(state)
                state.state = "succeeded"
            except Exception as error:
                state.state, state.error = "failed", str(error)[-LOG_TAIL_CHARACTERS:]
                log.error("Sandbox job %s failed: %s", job_id, str(error).splitlines()[0] if str(error) else error)
            finally:
                state.finished_at = time.time()

    def _mounts(self, job_id: str):
        import docker

        relative_job_dir = Path("sandbox_jobs") / job_id
        mounts = []
        for folder, read_only in (("input", True), ("output", False)):
            target = f"/job/{folder}"
            if self.sandbox.mount_mode == "volume":
                mount = docker.types.Mount(target, self.sandbox.data_volume, type="volume", read_only=read_only)
                mount["VolumeOptions"] = {"Subpath": str(relative_job_dir / folder)}
            else:
                source = str(self.sandbox.host_data_dir / relative_job_dir / folder)
                mount = docker.types.Mount(target, source, type="bind", read_only=read_only)
            mounts.append(mount)
        return mounts

    def _container_user(self, output_dir: Path) -> str:
        if self.sandbox.mount_mode == "volume":
            os.chown(output_dir, SANDBOX_USER_ID, SANDBOX_USER_ID)
            return f"{SANDBOX_USER_ID}:{SANDBOX_USER_ID}"
        return f"{os.getuid()}:{os.getgid()}"

    def _run(self, state: JobState) -> None:
        submission = state.submission
        state.state = "building"
        image = self.ensure_project_image(submission.project_id, submission.requirements)
        output_dir = self.settings.sandbox_jobs_dir / submission.job_id / "output"
        state.state = "running"
        log.info("Running sandbox job %s in %s (timeout %d s)", submission.job_id, image, submission.timeout_seconds)
        container = self._docker().containers.run(
            image, ["python", "/opt/sentinel/sandbox_job.py"], detach=True,
            mounts=self._mounts(submission.job_id), user=self._container_user(output_dir),
            network_mode="none", read_only=True, tmpfs={"/tmp": f"size={TMPFS_SIZE}"},
            cap_drop=["ALL"], security_opt=["no-new-privileges"], pids_limit=PROCESS_LIMIT,
            nano_cpus=int(self.sandbox.cpus * 1e9), mem_limit=f"{self.sandbox.memory_mb}m",
            memswap_limit=f"{self.sandbox.memory_mb}m", environment={"HOME": "/tmp", "PYTHONUNBUFFERED": "1"},
            labels={"sentinelml.stack": self.settings.application.stack_name, "sentinelml.job": submission.job_id},
        )
        try:
            exit_code = self._wait(container, submission.timeout_seconds)
            output = container.logs().decode("utf-8", errors="replace")
        finally:
            container.remove(force=True)
        (output_dir / "log.txt").write_text(output[-200_000:], encoding="utf-8")
        if exit_code == 137:
            raise RuntimeError(f"Killed (out of memory: limit {self.sandbox.memory_mb} MB)\n{output[-LOG_TAIL_CHARACTERS:]}")
        if exit_code != 0:
            raise RuntimeError(f"Exited with code {exit_code}\n{output[-LOG_TAIL_CHARACTERS:]}")
        log.info("Sandbox job %s succeeded", submission.job_id)

    @staticmethod
    def _wait(container, timeout_seconds: int) -> int:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            container.reload()
            if container.status in ("exited", "dead"):
                return int(container.attrs["State"]["ExitCode"])
            time.sleep(1)
        container.kill()
        raise RuntimeError(f"Timed out after {timeout_seconds} seconds and was stopped")


def create_runner_app(settings: Settings) -> FastAPI:
    runner = SandboxRunner(settings)
    token = read_or_create_secret(settings.secrets_dir, SANDBOX_TOKEN)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runner.start()
        yield

    app = FastAPI(title="SentinelML sandbox runner", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def check_token(presented: Optional[str]) -> None:
        if not presented or not hmac.compare_digest(presented, token):
            raise HTTPException(status_code=401, detail="Invalid sandbox token")

    @app.get("/health")
    def health(x_sandbox_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        check_token(x_sandbox_token)
        available, detail = runner.docker_status()
        return {"docker_available": available, "detail": detail, "queued": runner.queued_count()}

    @app.post("/jobs", status_code=202)
    def submit(submission: JobSubmission, x_sandbox_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        check_token(x_sandbox_token)
        return runner.submit(submission).view()

    @app.get("/jobs/{job_id}")
    def job_status(job_id: str, x_sandbox_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        check_token(x_sandbox_token)
        state = runner.jobs.get(job_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Unknown job {job_id}")
        return state.view()

    return app
