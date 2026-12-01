"""Background maintenance: retention cleanup, free-disk checks and registry availability."""
from __future__ import annotations

import logging
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Dict, Optional

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

log = logging.getLogger("sentinelml.maintenance")
RETENTION_INTERVAL_SECONDS = 3600
DISK_CHECK_INTERVAL_SECONDS = 3600
REGISTRY_SETUP_RETRY_SECONDS = 10


class MaintenanceWorker:
    def __init__(self, platform: "SentinelPlatform"):
        self.platform = platform
        self.disk_status: Dict[str, Any] = {}
        self.registry_ready = False
        self.registry_error: Optional[str] = None
        self._stop_requested = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self.check_disk_space()
        self._thread = threading.Thread(target=self._loop, name="sentinelml-maintenance", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_requested.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        next_retention = next_disk_check = time.monotonic()
        while not self._stop_requested.is_set():
            if self.platform.settings.mlflow_enabled:
                self.prepare_registry()
            now = time.monotonic()
            if now >= next_retention:
                next_retention = now + RETENTION_INTERVAL_SECONDS
                self.apply_retention()
            if now >= next_disk_check:
                next_disk_check = now + DISK_CHECK_INTERVAL_SECONDS
                self.check_disk_space()
            self._stop_requested.wait(REGISTRY_SETUP_RETRY_SECONDS)

    def prepare_registry(self) -> None:
        registry = self.platform.registry
        if not registry.is_available():
            self.registry_ready = False
            self.registry_error = f"MLflow is not reachable at {registry.tracking_url}"
            return
        was_ready = self.registry_ready
        self.registry_ready, self.registry_error = True, None
        if not was_ready:
            log.info("MLflow ready at %s", registry.tracking_url)

    def apply_retention(self) -> None:
        retention = self.platform.settings.retention
        now = datetime.now(timezone.utc)
        event_cutoff = (now - timedelta(days=retention.event_days)).isoformat(timespec="seconds")
        result_cutoff = (now - timedelta(days=retention.result_days)).isoformat(timespec="seconds")
        for project in self.platform.catalog.list_projects():
            try:
                database = self.platform.databases.get(project["id"])
                deleted = database.delete_expired(event_cutoff, result_cutoff)
                if deleted["events"] or deleted["batches"]:
                    database.reclaim_space()
                    log.info("Retention for project %d removed %d event(s) and %d batch result(s)",
                             project["id"], deleted["events"], deleted["batches"])
            except Exception:
                log.exception("Retention cleanup failed for project %d", project["id"])

    def check_disk_space(self) -> None:
        minimum_gb = self.platform.settings.retention.min_free_disk_gb
        try:
            usage = shutil.disk_usage(self.platform.settings.data_dir)
        except OSError as error:
            self.disk_status = {"error": str(error), "low": True}
            log.error("Cannot check free disk space: %s", error)
            return
        free_gb = usage.free / 1024 ** 3
        self.disk_status = {"free_gb": round(free_gb, 2), "minimum_gb": minimum_gb, "low": free_gb < minimum_gb}
        if self.disk_status["low"]:
            log.warning("Low disk space: %.1f GB free in %s (minimum %.1f GB)", free_gb,
                        self.platform.settings.data_dir, minimum_gb)
