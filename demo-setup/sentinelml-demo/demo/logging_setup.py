"""Console and rotating-file logging for the independently run demo services."""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "WARN": logging.WARNING,
          "ERROR": logging.ERROR, "FATAL": logging.CRITICAL}
HANDLER_FLAG = "_demo_managed"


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


def configure_logging(service: str) -> None:
    level = os.environ.get("DEMO_LOG_LEVEL", "INFO").upper()
    if level not in LEVELS:
        raise ValueError("DEMO_LOG_LEVEL must be DEBUG, INFO, WARN, ERROR or FATAL")
    try:
        size_mb = int(os.environ.get("DEMO_LOG_MAX_FILE_SIZE_MB", "10"))
        backups = int(os.environ.get("DEMO_LOG_MAX_BACKUP_FILES", "5"))
    except ValueError as error:
        raise ValueError("DEMO_LOG_MAX_FILE_SIZE_MB and DEMO_LOG_MAX_BACKUP_FILES must be integers") from error
    if size_mb < 1 or backups < 1:
        raise ValueError("DEMO_LOG_MAX_FILE_SIZE_MB and DEMO_LOG_MAX_BACKUP_FILES must be at least 1")
    directory = Path(os.environ.get("DEMO_LOG_DIR", "logs"))
    directory.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(directory / f"{service}.log", maxBytes=size_mb * 1024 * 1024,
                                       backupCount=backups, encoding="utf-8")
    logging.addLevelName(logging.WARNING, "WARN")
    logging.addLevelName(logging.CRITICAL, "FATAL")
    secrets = tuple(sorted((value for name in ("DEMO_CONTROL_TOKEN", "DEMO_PROJECT_API_KEY", "DEMO_MLFLOW_PASSWORD")
                            if (value := os.environ.get(name))), key=len, reverse=True))
    formatter = LogFormatter(secrets)
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, HANDLER_FLAG, False):
            root.removeHandler(handler)
            handler.close()
    for handler in (logging.StreamHandler(sys.stdout), file_handler):
        setattr(handler, HANDLER_FLAG, True)
        handler.setFormatter(formatter)
        root.addHandler(handler)
    root.setLevel(LEVELS[level])
    logging.getLogger("urllib3").setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
