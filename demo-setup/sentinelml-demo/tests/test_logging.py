import logging
import re

import pytest

from demo.logging_setup import configure_logging
from demo.__main__ import main


@pytest.fixture(autouse=True)
def restore_logging():
    root = logging.getLogger()
    level = root.level
    yield
    for handler in list(root.handlers):
        if getattr(handler, "_demo_managed", False):
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)


def test_service_logs_are_structured_redacted_and_rotated(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DEMO_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_LOG_MAX_FILE_SIZE_MB", "1")
    monkeypatch.setenv("DEMO_LOG_MAX_BACKUP_FILES", "2")
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-secret-token")
    monkeypatch.setenv("DEMO_PROJECT_API_KEY", "test-secret-token-longer")
    configure_logging("traffic")
    logger = logging.getLogger("demo.test")
    logger.warning("token %s", "test-secret-token-longer")
    line = (tmp_path / "traffic.log").read_text().strip()
    assert re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d \[WARN\] \[demo\.test\]", line)
    assert line.endswith("[REDACTED]") and "test-secret-token" not in line
    assert "[REDACTED]" in capsys.readouterr().out

    for _ in range(12):
        logger.info("%s", "x" * 250_000)
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "traffic.log", "traffic.log.1", "traffic.log.2",
    ]


@pytest.mark.parametrize("name,value", [
    ("DEMO_LOG_LEVEL", "verbose"),
    ("DEMO_LOG_MAX_FILE_SIZE_MB", "0"),
    ("DEMO_LOG_MAX_BACKUP_FILES", "invalid"),
])
def test_invalid_logging_configuration_fails(tmp_path, monkeypatch, name, value):
    monkeypatch.setenv("DEMO_LOG_DIR", str(tmp_path))
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        configure_logging("setup")


def test_missing_token_is_logged_and_returns_error(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_LOG_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_CONTROL_TOKEN", raising=False)
    assert main(["model-service"]) == 2
    assert "[ERROR] [demo] DEMO_CONTROL_TOKEN must be set" in (tmp_path / "model-service.log").read_text()


def test_logging_configuration_error_is_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DEMO_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("DEMO_LOG_LEVEL", "invalid")
    assert main(["setup"]) == 2
    assert "[FATAL] [demo.config]" in capsys.readouterr().err
