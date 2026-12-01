"""Project-specific Slack delivery with a persistent, bounded retry queue."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, Optional
from urllib.parse import urlsplit

import requests

from sentinelml.database import utc_now
from sentinelml.errors import ConflictError, DatabaseError, DependencyError, RequestValidationError
from sentinelml.project_database import ProjectDatabase

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

log = logging.getLogger("sentinelml.alerting")
SLACK_TIMEOUT_SECONDS = 5
RETRY_DELAYS_SECONDS = (5, 30, 120, 600)
WORKER_INTERVAL_SECONDS = 5
SEVERITY_ICONS = {"info": ":information_source:", "warning": ":warning:", "critical": ":rotating_light:"}
SLACK_PATH = re.compile(r"/services/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+")


def validate_slack_webhook(url: str) -> str:
    url = url.strip()
    try:
        parts = urlsplit(url)
        valid = (
            len(url) <= 2048 and parts.scheme == "https" and parts.netloc == "hooks.slack.com"
            and SLACK_PATH.fullmatch(parts.path) and not parts.query and not parts.fragment and parts.geturl() == url
        )
    except ValueError:
        valid = False
    if not valid:
        raise RequestValidationError("Enter a valid HTTPS Slack incoming webhook URL from hooks.slack.com")
    return url


def format_slack_message(project_name: str, severity: str, title: str, details: Dict[str, Any]) -> str:
    lines = [f"{SEVERITY_ICONS.get(severity, '')} *SentinelML · {project_name}*", f"*{title}*"]
    lines += [f"• {name.replace('_', ' ')}: {value}" for name, value in details.items() if value not in (None, "", [])]
    return "\n".join(lines)


def send_slack_message(webhook_url: str, text: str) -> tuple[bool, Optional[str]]:
    try:
        response = requests.post(webhook_url, json={"text": text}, timeout=SLACK_TIMEOUT_SECONDS, allow_redirects=False)
    except requests.RequestException as error:
        return False, f"Network error ({type(error).__name__})"
    if response.status_code != 200:
        return False, f"Slack returned HTTP {response.status_code}"
    if response.text.strip() != "ok":
        return False, "Slack returned an unexpected response"
    return True, None


def _destination_hash(webhook_url: str) -> str:
    return hashlib.sha256(webhook_url.encode("utf-8")).hexdigest()


class Notifier:
    def __init__(self, platform: "SentinelPlatform"):
        self.platform = platform
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def _path(self, project_id: int) -> Path:
        return self.platform.settings.secrets_dir / f"slack_project_{project_id}"

    def _read_webhook(self, project_id: int) -> Optional[str]:
        try:
            return validate_slack_webhook(self._path(project_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except OSError as error:
            raise DatabaseError("Cannot read the project's Slack configuration; check server logs and file permissions") from error

    def configure(self, project_id: int, webhook_url: str) -> None:
        webhook_url = validate_slack_webhook(webhook_url)
        path = self._path(project_id)
        with self._lock:
            self.platform.project(project_id)
            old_url = self._read_webhook(project_id)
            temporary: Optional[str] = None
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                descriptor, temporary = tempfile.mkstemp(prefix=".slack-", dir=path.parent)
                with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                    file.write(webhook_url)
                os.replace(temporary, path)
            except OSError as error:
                raise DatabaseError("Cannot save the project's Slack configuration; check file permissions") from error
            finally:
                if temporary is not None and os.path.exists(temporary):
                    os.unlink(temporary)
            if old_url != webhook_url:
                self.platform.databases.get(project_id).fail_pending_slack_deliveries()

    def disable(self, project_id: int) -> None:
        with self._lock:
            self.platform.project(project_id)
            try:
                self._path(project_id).unlink(missing_ok=True)
            except OSError as error:
                raise DatabaseError("Cannot remove the project's Slack configuration; check file permissions") from error
            self.platform.databases.get(project_id).fail_pending_slack_deliveries()

    def status(self, project_id: int, offset: int = 0) -> Dict[str, Any]:
        with self._lock:
            self.platform.project(project_id)
            url = self._read_webhook(project_id)
            return {"configured": bool(url), **self.platform.databases.get(project_id).slack_delivery_status(
                _destination_hash(url) if url else None, offset)}

    @contextmanager
    def project_deletion(self, project_id: int) -> Iterator[None]:
        with self._lock:
            self.disable(project_id)
            yield

    def test(self, project: Dict[str, Any]) -> None:
        with self._lock:
            self.platform.project(project["id"])
            url = self._read_webhook(project["id"])
            if not url:
                raise ConflictError("Configure a Slack webhook for this project first")
            sent, error = send_slack_message(url, f"SentinelML test notification for project: {project['name']}")
            if not sent:
                log.warning("Project %s: Slack test failed: %s", project["id"], error)
                raise DependencyError(f"Slack test failed: {error}")

    def retry(self, project_id: int, delivery_id: int) -> None:
        with self._lock:
            self.platform.project(project_id)
            url = self._read_webhook(project_id)
            if not url:
                raise ConflictError("Configure a Slack webhook for this project first")
            self.platform.databases.get(project_id).retry_slack_delivery(delivery_id, _destination_hash(url))
        self._wake.set()

    def alert(
        self, database: ProjectDatabase, project: Dict[str, Any], kind: str, severity: str, title: str,
        details: Optional[Dict[str, Any]] = None, batch_number: Optional[int] = None, notify: bool = True,
    ) -> None:
        details = details or {}
        with self._lock:
            try:
                url = self._read_webhook(project["id"]) if notify and severity == "critical" else None
            except DatabaseError:
                database.add_activity(kind, severity, title, details, batch_number)
                raise
            database.add_activity(kind, severity, title, details, batch_number, _destination_hash(url) if url else None)
        log_method = log.warning if severity in ("warning", "critical") else log.info
        log_method("Project %s: %s", project["name"], title)
        if url:
            self._wake.set()

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="sentinelml-slack", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=SLACK_TIMEOUT_SECONDS + 2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.process_due()
            except Exception:
                log.exception("Slack delivery worker failed; retrying")
            self._wake.wait(WORKER_INTERVAL_SECONDS)
            self._wake.clear()

    def process_due(self) -> None:
        for project in self.platform.catalog.list_projects():
            if self._stop.is_set():
                return
            try:
                self._process_project(project)
            except Exception:
                log.exception("Slack delivery worker failed for project %s; retrying", project["id"])

    def _process_project(self, project: Dict[str, Any]) -> None:
        with self._lock:
            if self.platform.catalog.get_project(project["id"]) is None:
                return
            database = self.platform.databases.get(project["id"])
            deliveries = database.due_slack_deliveries(utc_now())
        for candidate in deliveries:
            if self._stop.is_set():
                return
            with self._lock:
                if self.platform.catalog.get_project(project["id"]) is None:
                    return
                delivery = database.due_slack_delivery(candidate["id"], utc_now())
                if delivery is None:
                    continue
                url = self._read_webhook(project["id"])
                if not url or _destination_hash(url) != delivery["destination_hash"]:
                    database.record_slack_delivery(delivery["id"], "failed", delivery["attempts"], utc_now(),
                                                   "Slack destination changed or was removed")
                    continue
                text = format_slack_message(project["name"], delivery["severity"], delivery["title"], delivery["details"])
                sent, error = send_slack_message(url, text)
                attempts = delivery["attempts"] + 1
                if sent:
                    database.record_slack_delivery(delivery["id"], "delivered", attempts, utc_now(), None)
                else:
                    log.warning("Project %s: Slack delivery %s failed: %s", project["id"], delivery["id"], error)
                    if attempts > len(RETRY_DELAYS_SECONDS):
                        database.record_slack_delivery(delivery["id"], "failed", attempts, utc_now(), error)
                    else:
                        next_time = datetime.now(timezone.utc) + timedelta(seconds=RETRY_DELAYS_SECONDS[attempts - 1])
                        database.record_slack_delivery(delivery["id"], "pending", attempts,
                                                       next_time.isoformat(timespec="seconds"), error)
