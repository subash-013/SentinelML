"""Run an independent MLflow server with its own storage and basic authentication."""
from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "WARN": logging.WARNING,
          "ERROR": logging.ERROR, "FATAL": logging.CRITICAL}
CHILD_LEVEL = re.compile(r"\b(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\b")
log = logging.getLogger("mlflow.server")


class LogFormatter(logging.Formatter):
    def __init__(self, secrets: tuple[str, ...]):
        super().__init__("%(asctime)s [%(levelname)s] [%(name)s] %(message)s")
        self.secrets = secrets

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        return datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="seconds")

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        for secret in self.secrets:
            message = message.replace(secret, "[REDACTED]")
        return message


def configure_logging() -> None:
    level = os.environ.get("MLFLOW_LOG_LEVEL", "INFO").upper()
    if level not in LEVELS:
        raise ValueError("MLFLOW_LOG_LEVEL must be DEBUG, INFO, WARN, ERROR or FATAL")
    try:
        size_mb = int(os.environ.get("MLFLOW_LOG_MAX_FILE_SIZE_MB", "10"))
        backups = int(os.environ.get("MLFLOW_LOG_MAX_BACKUP_FILES", "5"))
    except ValueError as error:
        raise ValueError("MLFLOW_LOG_MAX_FILE_SIZE_MB and MLFLOW_LOG_MAX_BACKUP_FILES must be integers") from error
    if size_mb < 1 or backups < 1:
        raise ValueError("MLFLOW_LOG_MAX_FILE_SIZE_MB and MLFLOW_LOG_MAX_BACKUP_FILES must be at least 1")
    directory = Path(os.environ.get("MLFLOW_LOG_DIR", "logs"))
    directory.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(directory / "mlflow.log", maxBytes=size_mb * 1024 * 1024,
                                       backupCount=backups, encoding="utf-8")
    logging.addLevelName(logging.WARNING, "WARN")
    logging.addLevelName(logging.CRITICAL, "FATAL")
    secrets = tuple(sorted((value for name in ("MLFLOW_ADMIN_PASSWORD", "MLFLOW_SERVER_SECRET")
                            if (value := os.environ.get(name))), key=len, reverse=True))
    formatter = LogFormatter(secrets)
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_mlflow_managed", False):
            root.removeHandler(handler)
            handler.close()
    for handler in (logging.StreamHandler(sys.stdout), file_handler):
        setattr(handler, "_mlflow_managed", True)
        handler.setFormatter(formatter)
        root.addHandler(handler)
    root.setLevel(LEVELS[level])


def run_server(command: list[str]) -> int:
    log.info("Starting MLflow server")
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, bufsize=1, start_new_session=True)
    received_signal: int | None = None

    def forward_signal(signal_number: int, frame: object) -> None:
        nonlocal received_signal
        received_signal = signal_number
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal_number)
            except ProcessLookupError:
                pass

    previous_handlers = {number: signal.signal(number, forward_signal) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        assert process.stdout is not None
        for line in process.stdout:
            match = CHILD_LEVEL.search(line)
            level = match.group(1) if match else "INFO"
            level = {"WARNING": "WARN", "CRITICAL": "FATAL"}.get(level, level)
            log.log(LEVELS[level], "%s", line.rstrip())
        exit_code = process.wait()
        stopped_by_signal = received_signal is not None and exit_code in (-received_signal, 128 + received_signal)
        if exit_code != 0 and not stopped_by_signal:
            log.error("MLflow server exited with status %d", exit_code)
        else:
            log.info("MLflow server stopped")
        return exit_code if exit_code >= 0 else 128 - exit_code
    finally:
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            except ProcessLookupError:
                process.wait()


def main() -> int:
    try:
        configure_logging()
    except (OSError, ValueError) as error:
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        print(f"{timestamp} [FATAL] [mlflow.config] Cannot configure MLflow logging: {error}", file=sys.stderr)
        return 2
    username = os.environ.get("MLFLOW_ADMIN_USERNAME", "")
    password = os.environ.get("MLFLOW_ADMIN_PASSWORD", "")
    secret = os.environ.get("MLFLOW_SERVER_SECRET", "")
    if not username or not password or not secret:
        log.error("Set MLFLOW_ADMIN_USERNAME, MLFLOW_ADMIN_PASSWORD and MLFLOW_SERVER_SECRET")
        return 1
    try:
        data = Path("/data")
        data.mkdir(parents=True, exist_ok=True)
        (data / "artifacts").mkdir(exist_ok=True)
        auth_config = data / "basic_auth.ini"
        descriptor = os.open(auth_config, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(
                "[mlflow]\n"
                "default_permission = READ\n"
                f"database_uri = sqlite:///{data / 'auth.db'}\n"
                f"admin_username = {username}\n"
                f"admin_password = {password}\n"
                "authorization_function = mlflow.server.auth:authenticate_request_basic_auth\n"
            )
        os.environ["MLFLOW_AUTH_CONFIG_PATH"] = str(auth_config)
        os.environ["MLFLOW_FLASK_SERVER_SECRET_KEY"] = secret
        os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
        return run_server([
            "mlflow", "server", "--host", "0.0.0.0", "--port", "9903",
            "--backend-store-uri", f"sqlite:///{data / 'mlflow.db'}",
            "--artifacts-destination", str(data / "artifacts"), "--serve-artifacts",
            "--app-name", "basic-auth", "--allowed-hosts", "*", "--workers", "2",
        ])
    except (OSError, subprocess.SubprocessError):
        log.exception("MLflow startup or supervision failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
