"""Monitoring scheduler: turns pending events into batch jobs for a shared pool of workers (flow 5.3, rules R2/R4).

Projects never hold a worker while waiting for data. Each project has at most one job queued or
running, so its batches are processed in order and never by two workers at once.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from sentinelml.monitoring_job import run_monitoring_job

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

log = logging.getLogger("sentinelml.scheduler")
TICK_SECONDS = 1.0
FAILURE_BACKOFF_SECONDS = 60.0
NO_DATA_CHECK_SECONDS = 60.0
NO_DATA_TITLE = "No events received"


def _parse_utc(timestamp: str) -> datetime:
    return datetime.fromisoformat(timestamp)


class MonitoringScheduler:
    def __init__(self, platform: "SentinelPlatform"):
        self.platform = platform
        self.worker_count = platform.settings.capacity.monitoring_workers
        self.executor = ThreadPoolExecutor(max_workers=self.worker_count, thread_name_prefix="sentinelml-monitor")
        self._jobs: Dict[int, str] = {}
        self._queue_order: List[int] = []
        self._retry_after: Dict[int, float] = {}
        self._last_error: Dict[int, str] = {}
        self._lock = threading.Lock()
        self._stop_requested = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._next_no_data_check = 0.0

    # ----- lifecycle -----
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="sentinelml-scheduler", daemon=True)
        self._thread.start()
        log.info("Monitoring scheduler started with %d worker(s)", self.worker_count)

    def stop(self) -> None:
        self._stop_requested.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self.executor.shutdown(wait=True, cancel_futures=True)

    def _loop(self) -> None:
        while not self._stop_requested.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("Scheduler tick failed; retrying")
            self._stop_requested.wait(TICK_SECONDS)

    # ----- scheduling -----
    def tick(self, now: Optional[datetime] = None) -> int:
        """Queue one job for every active project that has a ready batch. Returns the number of jobs queued."""
        now = now or datetime.now(timezone.utc)
        submitted = 0
        for project in self.platform.catalog.list_projects(include_archived=False):
            if project["status"] != "active" or self._is_busy_or_backing_off(project["id"]):
                continue
            ready = self.next_ready_batch(project, now)
            if ready is not None:
                self._submit(project["id"], *ready)
                submitted += 1
        if time.monotonic() >= self._next_no_data_check:
            self._next_no_data_check = time.monotonic() + NO_DATA_CHECK_SECONDS
            self.check_for_silent_projects(now)
        return submitted

    def _is_busy_or_backing_off(self, project_id: int) -> bool:
        with self._lock:
            return project_id in self._jobs or self._retry_after.get(project_id, 0) > time.monotonic()

    def next_ready_batch(self, project: Dict[str, Any], now: datetime) -> Optional[Tuple[int, bool]]:
        """(model_version, is_partial) of the first pending group that is ready, else None (rule R4)."""
        database = self.platform.databases.get(project["id"])
        batch_size = int(project["settings"]["batch_size"])
        max_wait = timedelta(minutes=int(project["settings"]["max_batch_wait_minutes"]))
        min_partial = min(self.platform.settings.monitoring.min_partial_batch, batch_size)
        for group in database.pending_groups():
            version, pending = int(group["model_version"]), int(group["pending"])
            if pending >= batch_size:
                return version, False
            if now - _parse_utc(group["oldest_received_at"]) < max_wait:
                continue
            if pending >= min_partial:
                return version, True
            if version != project["baseline_version"]:
                skipped = database.skip_pending(version)
                database.add_activity("project", "info", f"Skipped {skipped} leftover event(s) of v{version}",
                                      {"reason": f"fewer than {min_partial} events and v{version} is no longer monitored"})
        return None

    def _submit(self, project_id: int, model_version: int, is_partial: bool) -> None:
        with self._lock:
            self._jobs[project_id] = "queued"
            self._queue_order.append(project_id)
        self.executor.submit(self._run, project_id, model_version, is_partial)

    def _run(self, project_id: int, model_version: int, is_partial: bool) -> None:
        with self._lock:
            self._jobs[project_id] = "running"
            if project_id in self._queue_order:
                self._queue_order.remove(project_id)
        try:
            run_monitoring_job(self.platform, project_id, model_version, is_partial)
            with self._lock:
                self._last_error.pop(project_id, None)
        except Exception as error:
            self._record_failure(project_id, error)
        finally:
            with self._lock:
                self._jobs.pop(project_id, None)

    def _record_failure(self, project_id: int, error: Exception) -> None:
        message = f"{type(error).__name__}: {error}"
        log.exception("Monitoring job for project %d failed", project_id)
        with self._lock:
            self._retry_after[project_id] = time.monotonic() + FAILURE_BACKOFF_SECONDS
            repeated = self._last_error.get(project_id) == message
            self._last_error[project_id] = message
        if repeated:
            return
        project = self.platform.catalog.get_project(project_id)
        if project is not None:
            self.platform.notifier.alert(self.platform.databases.get(project_id), project, "alert", "critical",
                                         "Monitoring job failed; retrying in 60 seconds", {"error": message[:500]})

    def check_for_silent_projects(self, now: datetime) -> None:
        hours = self.platform.settings.monitoring.no_data_alert_hours
        for project in self.platform.catalog.list_projects(include_archived=False):
            if project["status"] != "active":
                continue
            database = self.platform.databases.get(project["id"])
            last_event = database.event_counts()["last_received_at"] or project["updated_at"]
            if now - _parse_utc(last_event) < timedelta(hours=hours):
                continue
            previous_alert = database.last_activity("alert", NO_DATA_TITLE)
            if previous_alert and previous_alert["created_at"] >= last_event:
                continue
            self.platform.notifier.alert(database, project, "alert", "warning",
                                         f"{NO_DATA_TITLE} for {hours} hours; check the model service integration",
                                         {"last_event": last_event})

    # ----- introspection -----
    def status(self) -> Dict[str, Any]:
        with self._lock:
            running = [project_id for project_id, state in self._jobs.items() if state == "running"]
            return {"workers": self.worker_count, "running": running, "queued": list(self._queue_order)}

    def project_state(self, project_id: int) -> Dict[str, Any]:
        with self._lock:
            state = self._jobs.get(project_id)
            position = self._queue_order.index(project_id) + 1 if project_id in self._queue_order else None
            return {"job": state, "queue_position": position, "last_error": self._last_error.get(project_id)}
