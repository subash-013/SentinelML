"""Unified logging: ISO-8601 timestamps, INFO/WARN/ERROR/FATAL levels, console plus size-rotated file.

Standard library only, so the start script and supervisor can use it before dependencies exist.
"""
from __future__ import annotations

import logging
import re
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler

from sentinelml.errors import ConfigurationError
from sentinelml.settings import LoggingSettings

LOG_LINE_FORMAT = "%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
STRUCTURED_LINE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2} \[(DEBUG|INFO|WARN|ERROR|FATAL)\] ")
LEVELS_BY_NAME = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "FATAL": logging.CRITICAL,
}
_MANAGED_HANDLER_FLAG = "sentinelml_managed"
_SERVER_LOGGER_NAMES = ("uvicorn", "uvicorn.error", "uvicorn.access")

logging.addLevelName(logging.WARNING, "WARN")
logging.addLevelName(logging.CRITICAL, "FATAL")


class IsoTimestampFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        return datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="seconds")


def create_formatter() -> logging.Formatter:
    return IsoTimestampFormatter(LOG_LINE_FORMAT)


def create_rotating_file_handler(logging_settings: LoggingSettings) -> RotatingFileHandler:
    """File handler that rotates at the configured size and keeps the configured number of backups."""
    try:
        logging_settings.directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            logging_settings.file_path,
            maxBytes=logging_settings.max_file_size_bytes,
            backupCount=logging_settings.max_backup_files,
            encoding="utf-8",
        )
    except OSError as error:
        raise ConfigurationError(
            [f"Cannot open log file {logging_settings.file_path} (check SENTINEL_LOG_DIR permissions): {error}"]
        ) from error
    handler.setFormatter(create_formatter())
    return handler


def route_through_root_logger(logger_name: str) -> None:
    """Make a third-party logger that installs its own handlers use ours instead, for one consistent format."""
    third_party_logger = logging.getLogger(logger_name)
    third_party_logger.handlers.clear()
    third_party_logger.propagate = True


def configure_logging(logging_settings: LoggingSettings, write_file: bool = True) -> None:
    """Send every log record to the terminal and, unless a supervisor owns the file, to the rotating log file."""
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        if getattr(handler, _MANAGED_HANDLER_FLAG, False):
            root_logger.removeHandler(handler)
            handler.close()

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    handlers[0].setFormatter(create_formatter())
    if write_file:
        handlers.append(create_rotating_file_handler(logging_settings))
    for handler in handlers:
        setattr(handler, _MANAGED_HANDLER_FLAG, True)
        root_logger.addHandler(handler)
    root_logger.setLevel(LEVELS_BY_NAME[logging_settings.level])

    # urllib3 DEBUG records include request paths, which contain Slack webhook secrets.
    logging.getLogger("urllib3").setLevel(logging.INFO)
    for logger_name in _SERVER_LOGGER_NAMES:
        route_through_root_logger(logger_name)
