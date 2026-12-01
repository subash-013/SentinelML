"""A bounded warning -> critical walkthrough, verified by real monitoring feedback."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
from typing import TYPE_CHECKING, Any, Dict, Iterator

import pandas as pd
import requests

from demo.dataset import FEATURES, TARGET

if TYPE_CHECKING:
    from demo.traffic import TrafficGenerator

log = logging.getLogger("demo.scenario")
FEEDBACK_TIMEOUT_SECONDS = 120
MAX_SCENARIO_EVENTS = 20000


class ScenarioError(RuntimeError):
    pass


class ScenarioCancelled(Exception):
    pass


def candidate_batches(normal: pd.DataFrame, drifted: pd.DataFrame, size: int) -> Iterator[pd.DataFrame]:
    """Keep complete Adult rows and labels together while progressively concentrating the population."""
    concentrated = drifted[
        (drifted["age"] >= drifted["age"].median()) &
        (drifted["education-num"] >= drifted["education-num"].quantile(0.75))
    ]
    for source in (drifted, concentrated):
        if source.empty:
            continue
        for share in (0.25, 0.5, 0.75, 1.0):
            shifted = round(size * share)
            frame = pd.concat([
                normal.sample(n=size - shifted, replace=size - shifted > len(normal), random_state=42),
                source.sample(n=shifted, replace=shifted > len(source), random_state=43),
            ], ignore_index=True)
            yield frame.sample(frac=1, random_state=44).reset_index(drop=True)


class StagedScenario:
    def __init__(self, generator: TrafficGenerator):
        self.generator = generator
        self.cancelled = threading.Event()
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = {
            "active": True, "phase": "preparing", "message": "Checking project readiness and calibrating traffic.",
            "sent": 0, "total": 0, "batches": [], "request_id": None,
        }
        self._session = requests.Session()

    @property
    def active(self) -> bool:
        with self._lock:
            return self._state["active"]

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._state, batches=[dict(batch) for batch in self._state["batches"]])

    def _update(self, **changes: Any) -> None:
        with self._lock:
            self._state.update(changes)

    def _check_cancelled(self) -> None:
        if self.cancelled.is_set():
            raise ScenarioCancelled()

    def _api(self, path: str, features: list[Dict[str, Any]] | None = None) -> Dict[str, Any]:
        self._check_cancelled()
        settings = self.generator.settings
        url = f"{settings.network.api_base_url}/api/projects/{settings.project_id}/{path}"
        try:
            response = self._session.request(
                "GET" if features is None else "POST", url,
                headers={"X-API-Key": settings.api_key},
                **({"json": {"features": features}} if features is not None else {}),
                timeout=15,
            )
        except requests.RequestException as error:
            raise ScenarioError("Cannot reach SentinelML; check the demo SentinelML URL and network.") from error
        if response.status_code != 200:
            raise ScenarioError(f"SentinelML {path} returned HTTP {response.status_code}; check project access and readiness.")
        try:
            return response.json()
        except ValueError as error:
            raise ScenarioError(f"SentinelML {path} returned invalid JSON.") from error

    def _snapshot(self) -> Dict[str, Any]:
        status = self._api("monitoring-status")
        if status["status"] != "active":
            raise ScenarioError("The configured project must be active.")
        if status["deployed_version"] != status["baseline_version"] or not status["deployed_version"]:
            raise ScenarioError("Wait for the deployed model and monitoring baseline to match.")
        if status["monitoring"]["last_error"]:
            raise ScenarioError("Monitoring reports an error; resolve it in SentinelML before running the scenario.")
        return status

    def _preflight(self) -> Dict[str, Any]:
        status = self._snapshot()
        if status["retraining_blocker"]:
            raise ScenarioError(f"Retraining unavailable: {status['retraining_blocker']}.")
        if status["candidate_pending"]:
            raise ScenarioError("A model is awaiting approval or deployment. Resolve it before another scenario.")
        request = status["retraining_request"]
        if request and request["status"] in ("requested", "waiting_for_labels", "training"):
            raise ScenarioError("A retraining request is already open. Complete it before another scenario.")
        if status["cooldown_remaining_batches"]:
            raise ScenarioError("Retraining is in cooldown. Process more normal batches before another scenario.")
        size = status["batch_size"]
        critical_batches = max(1, math.ceil(status["min_labelled_events"] / size))
        total = size * (1 + critical_batches)
        if not 100 <= size <= 10000 or total > MAX_SCENARIO_EVENTS:
            raise ScenarioError("Scenario requires a batch size of 100-10000 and at most 20000 total events.")
        self._update(total=total)
        return status

    def _calibrate(self, size: int, version: int) -> Dict[str, pd.DataFrame]:
        directory = self.generator.settings.output_dir / "staged-scenario"
        manifest_path = directory / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                saved = {}
                for stage in ("warning", "critical"):
                    path = directory / f"{stage}.csv"
                    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["sha256"][stage]:
                        raise ScenarioError("Saved scenario data changed; restore it or move the staged-scenario directory aside.")
                    saved[stage] = pd.read_csv(path)
                if all(len(frame) == size for frame in saved.values()):
                    results = {stage: self._api("drift-preview", frame[FEATURES].to_dict("records"))
                               for stage, frame in saved.items()}
                    if all(result["model_version"] == version and result["data_drift_status"] == stage
                           for stage, result in results.items()):
                        self._update(source="saved")
                        return saved
                self._update(message="Saved batches do not match this baseline or batch size; recalibrating.")
                log.info("Saved scenario no longer matches; recalibrating against the current baseline")
            except (OSError, ValueError, KeyError) as error:
                raise ScenarioError("Cannot read saved scenario data; restore it or move the staged-scenario directory aside.") from error
        pools = self.generator.pools
        selected: Dict[str, pd.DataFrame] = {}
        for frame in candidate_batches(pools["normal"].frame, pools["drifted"].frame, size):
            result = self._api("drift-preview", frame[FEATURES].to_dict("records"))
            if result["model_version"] != version:
                raise ScenarioError("Baseline changed during calibration; start again after deployment settles.")
            severity = result["data_drift_status"]
            if severity in ("warning", "critical") and severity not in selected:
                selected[severity] = frame
            if len(selected) == 2:
                self._update(source="calibrated")
                return selected
        raise ScenarioError("These sample pools cannot produce both warning and critical at the current thresholds. "
                            "No scenario traffic was sent; use a compatible demo baseline or regenerate the demo pools.")

    def _wait_idle(self) -> Dict[str, Any]:
        deadline = time.monotonic() + FEEDBACK_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            status = self._snapshot()
            if not status["monitoring"]["job"]:
                if status["events"]["pending"]:
                    raise ScenarioError("Pending events would mix demo stages. Let normal traffic finish a full batch, "
                                        "stop other producers and retry.")
                return status
            if self.cancelled.wait(1):
                raise ScenarioCancelled()
        raise ScenarioError("Monitoring did not become idle within 120 seconds.")

    def _send_batch(self, frame: pd.DataFrame, version: int) -> None:
        interval = 1 / self.generator.settings.demo.requests_per_second
        for features, label in zip(frame[FEATURES].to_dict("records"), frame[TARGET].astype(str), strict=True):
            self._check_cancelled()
            started = time.monotonic()
            if not self.generator._send_one((features, label)):
                raise ScenarioError("Prediction or CSV recording failed; check the traffic service's last error.")
            if self.generator.model_version != version:
                raise ScenarioError("The model version changed during the scenario; start again after deployment settles.")
            with self._lock:
                self._state["sent"] += 1
            if self.cancelled.wait(max(0, interval - (time.monotonic() - started))):
                raise ScenarioCancelled()

    def _wait_batch(self, before: Dict[str, Any], expected: str) -> Dict[str, Any]:
        deadline = time.monotonic() + FEEDBACK_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            self._check_cancelled()
            status = self._snapshot()
            batch = status["latest_batch"]
            previous = before["latest_batch"]["batch_number"] if before["latest_batch"] else 0
            if batch and batch["batch_number"] > previous and batch["action"] != "Pending" and not status["monitoring"]["job"]:
                if (batch["batch_number"] != previous + 1 or batch["n_events"] != before["batch_size"] or
                        status["events"]["received_total"] != before["events"]["received_total"] + before["batch_size"] or
                        status["events"]["pending"] or batch["model_version"] != before["deployed_version"]):
                    raise ScenarioError("Other traffic, a partial batch or a model change interrupted stage isolation. "
                                        "Stop other producers and retry.")
                if batch["data_drift_status"] != expected:
                    raise ScenarioError(f"Expected {expected}, but monitoring observed {batch['data_drift_status']}. "
                                        "The baseline or thresholds may have changed; the scenario has stopped.")
                with self._lock:
                    self._state["batches"].append({
                        "batch_number": batch["batch_number"], "status": expected,
                        "n_drifted": batch["n_drifted"], "n_features": batch["n_features"],
                    })
                log.info("Scenario confirmed %s in batch %s (%s/%s features)",
                         expected, batch["batch_number"], batch["n_drifted"], batch["n_features"])
                return status
            if self.cancelled.wait(1):
                raise ScenarioCancelled()
        raise ScenarioError("Timed out waiting for the monitored batch. Check event delivery and the scheduler.")

    def _save(self, frames: Dict[str, pd.DataFrame], version: int, request_id: int) -> None:
        directory = self.generator.settings.output_dir / "staged-scenario"
        directory.mkdir(parents=True, exist_ok=True)
        hashes = {}
        for stage, frame in frames.items():
            content = frame.to_csv(index=False).encode("utf-8")
            hashes[stage] = hashlib.sha256(content).hexdigest()
            temporary = directory / f"{stage}.csv.tmp"
            temporary.write_bytes(content)
            temporary.replace(directory / f"{stage}.csv")
        manifest = {
            "format_version": 1, "sha256": hashes, "project_id": self.generator.settings.project_id,
            "model_version": version, "batch_size": len(frames["warning"]),
            "verified_batches": self.status()["batches"], "retraining_request_id": request_id,
            "labels": "manual", "approval": "manual",
        }
        temporary = directory / "manifest.json.tmp"
        temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        temporary.replace(directory / "manifest.json")

    def run(self) -> None:
        drift_before = self.generator.drift_injected
        try:
            with self.generator._send_lock:
                before = self._preflight()
            version = before["deployed_version"]
            frames = self._calibrate(before["batch_size"], version)
            before = self._wait_idle()
            if before["deployed_version"] != version or before["batch_size"] != len(frames["warning"]):
                raise ScenarioError("The project changed during calibration; start again.")
            stages = ["warning"] + ["critical"] * max(
                1, math.ceil(before["min_labelled_events"] / before["batch_size"]))
            for stage in stages:
                self._update(phase=stage, message=f"Sending a calibrated {stage} batch through the model gateway.")
                self.generator.drift_injected = True
                self._send_batch(frames[stage], version)
                self._update(message=f"Waiting for SentinelML to confirm {stage}.")
                before = self._wait_batch(before, stage)
                if stage == "warning":
                    request = before["retraining_request"]
                    if request and request["status"] in ("requested", "waiting_for_labels", "training"):
                        raise ScenarioError("Retraining was triggered before the critical stage (check model performance).")
            request = before["retraining_request"]
            critical_number = next(batch["batch_number"] for batch in self.status()["batches"]
                                   if batch["status"] == "critical")
            if not request or request["trigger_batch"] != critical_number or request["model_version"] != version:
                raise ScenarioError("Critical drift was confirmed but no matching retraining request was created. "
                                    "Check the batch action in SentinelML.")
            if request["status"] not in ("waiting_for_labels", "training", "candidate_ready", "rejected"):
                raise ScenarioError(f"Retraining is {request['status']}; inspect the request in SentinelML.")
            self._save(frames, version, request["id"])
            messages = {
                "waiting_for_labels": ("awaiting_labels", "Download the labels CSV and upload it in SentinelML to start training."),
                "training": ("training", "Enough labels were already available; training is running in SentinelML."),
                "candidate_ready": ("awaiting_approval", f"Candidate v{request['candidate_version']} is ready. Review it in Models and approve manually."),
                "rejected": ("candidate_rejected", "The candidate did not meet the improvement threshold. Review the real evaluation in Models."),
            }
            phase, message = messages[request["status"]]
            self._update(phase=phase, request_id=request["id"],
                         message=f"Verified traffic batches saved for replay; traffic stopped. {message} After the new "
                                 "model is deployed, use Start manual traffic: it adapts to the deployed model.")
        except ScenarioCancelled:
            self._update(phase="cancelled", message="Scenario stopped. Events already sent and their labels are retained.")
        except (ScenarioError, requests.RequestException, KeyError, TypeError, ValueError, OSError) as error:
            log.exception("Staged demo stopped")
            self._update(phase="failed", message=str(error))
        finally:
            self._session.close()
            self.generator.running = False
            self.generator.drift_injected = drift_before  # manual traffic must not inherit the staged drift
            self._update(active=False)
