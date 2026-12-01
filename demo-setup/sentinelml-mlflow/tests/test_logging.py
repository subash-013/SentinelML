import logging
import os
import re
import subprocess
import sys
import time

import pytest

from server import configure_logging, run_server


@pytest.fixture(autouse=True)
def restore_logging():
    root = logging.getLogger()
    level = root.level
    yield
    for handler in list(root.handlers):
        if getattr(handler, "_mlflow_managed", False):
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)


def test_logs_are_structured_redacted_and_rotated(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MLFLOW_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("MLFLOW_LOG_MAX_FILE_SIZE_MB", "1")
    monkeypatch.setenv("MLFLOW_LOG_MAX_BACKUP_FILES", "2")
    monkeypatch.setenv("MLFLOW_ADMIN_PASSWORD", "test-secret-password")
    monkeypatch.setenv("MLFLOW_SERVER_SECRET", "test-secret-password-longer")
    configure_logging()
    logger = logging.getLogger("mlflow.test")
    logger.warning("password %s", "test-secret-password-longer")
    line = (tmp_path / "mlflow.log").read_text().strip()
    assert re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d \[WARN\] \[mlflow\.test\]", line)
    assert line.endswith("[REDACTED]") and "test-secret-password" not in line
    assert "[REDACTED]" in capsys.readouterr().out
    for _ in range(12):
        logger.info("%s", "x" * 250_000)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["mlflow.log", "mlflow.log.1", "mlflow.log.2"]


@pytest.mark.parametrize("name,value", [
    ("MLFLOW_LOG_LEVEL", "verbose"),
    ("MLFLOW_LOG_MAX_FILE_SIZE_MB", "0"),
    ("MLFLOW_LOG_MAX_BACKUP_FILES", "invalid"),
])
def test_invalid_logging_configuration_fails(tmp_path, monkeypatch, name, value):
    monkeypatch.setenv("MLFLOW_LOG_DIR", str(tmp_path))
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        configure_logging()


def test_supervisor_forwards_termination_and_preserves_child_output(tmp_path):
    script = (
        "import server, sys; server.configure_logging(); "
        "sys.exit(server.run_server([sys.executable, '-u', '-c', "
        "\"import time; print('worker ready', flush=True); time.sleep(60)\"]))"
    )
    process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True,
                               env={**os.environ, "MLFLOW_LOG_DIR": str(tmp_path)})
    try:
        deadline = time.monotonic() + 10
        log_file = tmp_path / "mlflow.log"
        while time.monotonic() < deadline:
            if log_file.exists() and "worker ready" in log_file.read_text():
                break
            time.sleep(0.05)
        else:
            pytest.fail("Supervised process did not become ready")
        process.terminate()
        output, _ = process.communicate(timeout=10)
        assert process.returncode == 143
        assert "worker ready" in output
        assert "[INFO] [mlflow.server] MLflow server stopped" in output
        assert "exited with status" not in output
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def test_supervisor_propagates_child_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MLFLOW_LOG_DIR", str(tmp_path))
    configure_logging()
    result = run_server([sys.executable, "-c", "import sys; print('ERROR failed'); sys.exit(7)"])
    assert result == 7
    assert "[ERROR] [mlflow.server] ERROR failed" in capsys.readouterr().out
