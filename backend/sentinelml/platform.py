"""Wires the SentinelML services together; shared by the API and the command line."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict

from sentinelml.alerting import Notifier
from sentinelml.auth import SessionSigner
from sentinelml.baselines import BaselineCache
from sentinelml.catalog_database import CatalogDatabase
from sentinelml.errors import NotFoundError
from sentinelml.ingestion import IngestionService
from sentinelml.maintenance import MaintenanceWorker
from sentinelml.model_lifecycle import ModelLifecycle
from sentinelml.model_registry import ModelRegistry
from sentinelml.project_database import ProjectDatabase
from sentinelml.projects import ProjectService
from sentinelml.retraining import RetrainingOrchestrator
from sentinelml.sandbox_client import SandboxClient
from sentinelml.scheduler import MonitoringScheduler
from sentinelml.secrets_store import SESSION_KEY, read_or_create_secret
from sentinelml.settings import Settings

log = logging.getLogger("sentinelml.platform")
SANDBOX_STATUS_TTL_SECONDS = 10.0


class ProjectDatabases:
    """One ProjectDatabase object per project, so every file has exactly one in-process writer lock."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._databases: Dict[int, ProjectDatabase] = {}
        self._lock = threading.Lock()

    def get(self, project_id: int) -> ProjectDatabase:
        with self._lock:
            database = self._databases.get(project_id)
            if database is None:
                database = ProjectDatabase(self.settings.database.project_path(project_id), self.settings.database.auto_setup)
                self._databases[project_id] = database
            return database

    def remove(self, project_id: int) -> None:
        with self._lock:
            self._databases.pop(project_id, None)
        path = self.settings.database.project_path(project_id)
        for suffix in ("", "-wal", "-shm"):
            path.with_name(path.name + suffix).unlink(missing_ok=True)


class SentinelPlatform:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.catalog = CatalogDatabase(settings.database.catalog_path, settings.database.auto_setup)
        self.databases = ProjectDatabases(settings)
        self.registry = ModelRegistry(settings)
        self.sandbox = SandboxClient(settings)
        self.notifier = Notifier(self)
        self.baselines = BaselineCache(settings, self.catalog)
        self.ingestion = IngestionService(settings, self.catalog)
        self.retraining = RetrainingOrchestrator(self)
        self.lifecycle = ModelLifecycle(self)
        self.projects = ProjectService(self)
        self.scheduler = MonitoringScheduler(self)
        self.maintenance = MaintenanceWorker(self)
        session_secret = settings.security.secret_key or read_or_create_secret(settings.secrets_dir, SESSION_KEY)
        self.sessions = SessionSigner(session_secret, settings.security.session_hours)
        self._sandbox_status: Dict[str, Any] = {}
        self._sandbox_checked_at = 0.0
        self._sandbox_lock = threading.Lock()

    def start(self) -> None:
        interrupted = self.catalog.fail_interrupted_work("Interrupted by a SentinelML restart; start it again")
        if any(interrupted.values()):
            log.warning("Marked work interrupted by the last shutdown as failed: %s", interrupted)
        self.notifier.start()
        self.scheduler.start()
        self.maintenance.start()

    def stop(self) -> None:
        self.scheduler.stop()
        self.maintenance.stop()
        self.retraining.shutdown()
        self.notifier.stop()

    def project(self, project_id: int) -> Dict[str, Any]:
        project = self.catalog.get_project(project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found")
        return project

    def sandbox_status(self) -> Dict[str, Any]:
        with self._sandbox_lock:
            if time.monotonic() - self._sandbox_checked_at > SANDBOX_STATUS_TTL_SECONDS:
                self._sandbox_status = self.sandbox.status()
                self._sandbox_checked_at = time.monotonic()
            return self._sandbox_status

    def sandbox_available(self) -> bool:
        return bool(self.sandbox_status().get("available"))

    def project_requirements(self, project_id: int) -> str:
        requirements_path = self.settings.project_files_dir(project_id) / "requirements.txt"
        return requirements_path.read_text(encoding="utf-8") if requirements_path.exists() else ""
