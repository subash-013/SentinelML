#!/usr/bin/env python3
"""Runs start.sh's steps and the application services, logging everything to the terminal and the rotating log file.

    supervisor.py message LEVEL COMPONENT TEXT...      write one log line
    supervisor.py step COMPONENT TITLE -- COMMAND...   run a command, streaming its output; exits with its status
    supervisor.py serve local|docker                   run the services until one fails or Ctrl+C is pressed

Uses the standard library plus sentinelml.settings / sentinelml.logging_setup, so it works before any dependency is installed.
The supervisor is the only writer of the log file; child processes log to the terminal only (SENTINEL_SUPERVISED=1).
"""
from __future__ import annotations

import logging
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from sentinelml.errors import ConfigurationError  # noqa: E402
from sentinelml.logging_setup import (  # noqa: E402
    LEVELS_BY_NAME,
    STRUCTURED_LINE_PATTERN,
    IsoTimestampFormatter,
    create_rotating_file_handler,
)
from sentinelml.settings import CONFIG_FILE_NAME, WILDCARD_HOSTS, Settings, load_settings  # noqa: E402

STARTUP_TIMEOUT_SECONDS = 300
READINESS_POLL_SECONDS = 0.5
SHUTDOWN_GRACE_SECONDS = 15
ERROR_LINE_PATTERN = re.compile(r"^(ERROR\b|npm ERR|npm error|Traceback \(most recent call last\))")
WARNING_LINE_PATTERN = re.compile(r"^(WARNING\b|npm warn|npm WARN)", re.IGNORECASE)
PASSTHROUGH_FLAG = "supervisor_passthrough"


class PassthroughFormatter(IsoTimestampFormatter):
    """Child lines that already carry the standard timestamp/level/component prefix are written unchanged."""

    def format(self, record: logging.LogRecord) -> str:
        if getattr(record, PASSTHROUGH_FLAG, False):
            return record.getMessage()
        return super().format(record)


def load_runtime_settings() -> Settings:
    """Settings from config.env. An invalid file falls back to defaults so logging still works; the
    start script's validation step is what reports the actual problem."""
    try:
        return load_settings()
    except ConfigurationError:
        return load_settings(environ={})


def configure_supervisor_logging(settings: Settings) -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(LEVELS_BY_NAME[settings.logging.level])
    console_handler = logging.StreamHandler(sys.stdout)
    file_handler = create_rotating_file_handler(settings.logging)
    for handler in (console_handler, file_handler):
        handler.setFormatter(PassthroughFormatter("%(asctime)s [%(levelname)s] [%(name)s] %(message)s"))
        root_logger.addHandler(handler)


def emit_child_line(component: str, line: str) -> None:
    """Log one line of child output, keeping the child's own structured prefix when it has one."""
    if STRUCTURED_LINE_PATTERN.match(line):
        logging.getLogger(component).log(logging.CRITICAL, line, extra={PASSTHROUGH_FLAG: True})
        return
    level = logging.ERROR if ERROR_LINE_PATTERN.match(line) else logging.WARNING if WARNING_LINE_PATTERN.match(line) else logging.INFO
    logging.getLogger(component).log(level, line)


def child_environment(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    environment = {**os.environ, "SENTINEL_SUPERVISED": "1", "PYTHONUNBUFFERED": "1"}
    existing_python_path = environment.get("PYTHONPATH")
    module_paths = str(PROJECT_ROOT / "backend")
    environment["PYTHONPATH"] = f"{module_paths}{os.pathsep}{existing_python_path}" if existing_python_path else module_paths
    environment.update(extra or {})
    return environment


def start_process(command: Sequence[str], working_dir: Path, environment: Dict[str, str]) -> subprocess.Popen:
    # A new session lets us stop the whole process tree (npm starts node, compose starts containers).
    return subprocess.Popen(
        list(command), cwd=working_dir, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, start_new_session=True,
    )


def stop_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=SHUTDOWN_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        logging.getLogger("supervisor").debug("Process %d had already exited", process.pid)


def run_step(component: str, title: str, command: Sequence[str]) -> int:
    log = logging.getLogger(component)
    log.info("%s", title)
    try:
        process = start_process(command, PROJECT_ROOT, child_environment())
    except OSError as error:
        log.critical("Cannot start '%s' for step '%s': %s", command[0], title, error)
        return 127
    for line in process.stdout:
        emit_child_line(component, line.rstrip("\n"))
    exit_code = process.wait()
    if exit_code != 0:
        log.error("Step failed with exit code %d: %s", exit_code, title)
    return exit_code


# ----- services -----
@dataclass
class Service:
    component: str
    command: List[str]
    working_dir: Path
    extra_environment: Dict[str, str] = field(default_factory=dict)
    one_shot: bool = False  # expected to finish (exit code 0) while the others keep running


def public_url(host: str, port: int) -> str:
    reachable_host = "localhost" if host in WILDCARD_HOSTS else host
    return f"http://{reachable_host}:{port}"


def ui_url(settings: Settings) -> str:
    return public_url(settings.network.ui_host, settings.network.ui_port)


def docker_is_usable() -> bool:
    try:
        return subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def services_for_mode(mode: str, settings: Settings) -> List[Service]:
    if mode == "docker":
        # Docker's own json-file log driver counts the active file too, hence + 1.
        docker_environment = {"SENTINEL_DOCKER_LOG_MAX_FILES": str(settings.logging.max_backup_files + 1)}
        return [Service("compose", ["docker", "compose", "--env-file", "config.env", "up", "--force-recreate"], PROJECT_ROOT, docker_environment)]
    python = str(PROJECT_ROOT / "backend" / ".venv" / "bin" / "python")
    services = [
        Service("backend", [python, "-m", "sentinelml", "serve"], PROJECT_ROOT),
        Service("frontend", ["npm", "run", "preview"], PROJECT_ROOT / "frontend",
                {"SENTINEL_API_BASE_URL": settings.network.api_base_url}),
    ]
    if settings.sandbox.enabled and docker_is_usable():
        services.insert(1, Service("sandbox", [python, "-m", "sentinelml", "sandbox-runner"], PROJECT_ROOT,
                                   {"SENTINEL_SANDBOX_MOUNT_MODE": "bind"}))
    else:
        logging.getLogger("supervisor").warning(
            "Docker is not usable, so the sandbox runner is not started: retraining and generated reference "
            "predictions are unavailable (projects must upload reference predictions)")
    return services


def first_failed_process(running: Dict[str, Tuple[Service, subprocess.Popen]]) -> Optional[Tuple[str, int]]:
    """(component, exit code) of a service that stopped when it should not have; finished one-shots are removed."""
    for component, (service, process) in list(running.items()):
        exit_code = process.poll()
        if exit_code is None:
            continue
        if service.one_shot and exit_code == 0:
            logging.getLogger("supervisor").info("%s finished", component)
            del running[component]
            continue
        return component, exit_code
    return None


def announce_urls(settings: Settings, mode: str) -> None:
    network = settings.network
    log = logging.getLogger("supervisor")
    log.info("System ready")
    log.info("  Dashboard:   %s   (sign in as %s)", ui_url(settings), settings.security.admin_username)
    if mode == "local":
        log.info("  API docs:    %s/docs", public_url(network.api_host, network.api_port))
    else:
        log.info("  API:         %s/api", ui_url(settings))
    if settings.mlflow_enabled:
        log.info("  External MLflow UI: %s", network.mlflow_public_url)
    log.info("  Log file:    %s", settings.logging.file_path)


def wait_until_ready(settings: Settings, mode: str, output_lines: "queue.Queue[Tuple[str, str]]",
                     running: Dict[str, Tuple[Service, subprocess.Popen]]) -> bool:
    health_url = f"{ui_url(settings)}/api/health"
    log = logging.getLogger("supervisor")
    log.info("Waiting for the dashboard and API at %s", ui_url(settings))
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        drain_output(output_lines, timeout=0.25)
        failed = first_failed_process(running)
        if failed:
            log.error("%s exited with code %s before the system became ready", *failed)
            return False
        try:
            with urllib.request.urlopen(health_url, timeout=2) as response:
                if response.status == 200:
                    announce_urls(settings, mode)
                    return True
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(READINESS_POLL_SECONDS)
    log.error("The system did not become ready within %d seconds (checked %s)", STARTUP_TIMEOUT_SECONDS, health_url)
    return False


def drain_output(output_lines: "queue.Queue[Tuple[str, str]]", timeout: float) -> None:
    try:
        component, line = output_lines.get(timeout=timeout)
    except queue.Empty:
        return
    emit_child_line(component, line)
    while not output_lines.empty():
        component, line = output_lines.get_nowait()
        emit_child_line(component, line)


def forward_output(component: str, process: subprocess.Popen, output_lines: "queue.Queue[Tuple[str, str]]") -> None:
    for line in process.stdout:
        output_lines.put((component, line.rstrip("\n")))


def _raise_keyboard_interrupt(signal_number: int, frame: object) -> None:
    raise KeyboardInterrupt()


def occupied_ports(settings: Settings) -> List[str]:
    """Describe each configured service port that already accepts connections (local mode only)."""
    network = settings.network
    checks = [
        ("dashboard", network.ui_host, network.ui_port, "SENTINEL_UI_PORT"),
        ("API", network.api_host, network.api_port, "SENTINEL_API_PORT"),
        ("sandbox runner", network.sandbox_runner_host, network.sandbox_runner_port, "SENTINEL_SANDBOX_RUNNER_PORT"),
    ]
    occupied: List[str] = []
    for service_name, host, port, config_key in checks:
        probe_host = "127.0.0.1" if host in WILDCARD_HOSTS else host
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            if probe.connect_ex((probe_host, port)) == 0:
                occupied.append(
                    f"{service_name} port {port} is already in use by another process; "
                    f"stop it or change {config_key} in {CONFIG_FILE_NAME}"
                )
    return occupied


def serve(mode: str, settings: Settings) -> int:
    log = logging.getLogger("supervisor")
    if mode == "local":
        port_conflicts = occupied_ports(settings)
        for conflict in port_conflicts:
            log.critical("%s", conflict)
        if port_conflicts:
            return 1
    output_lines: "queue.Queue[Tuple[str, str]]" = queue.Queue()
    running: Dict[str, Tuple[Service, subprocess.Popen]] = {}
    processes: List[subprocess.Popen] = []
    readers: List[threading.Thread] = []
    signal.signal(signal.SIGTERM, _raise_keyboard_interrupt)
    try:
        for service in services_for_mode(mode, settings):
            log.info("Starting %s: %s", service.component, " ".join(service.command))
            try:
                process = start_process(service.command, service.working_dir, child_environment(service.extra_environment))
            except OSError as error:
                log.critical("Cannot start %s ('%s'): %s", service.component, service.command[0], error)
                return 1
            running[service.component] = (service, process)
            processes.append(process)
            reader = threading.Thread(target=forward_output, args=(service.component, process, output_lines), daemon=True)
            reader.start()
            readers.append(reader)

        if not wait_until_ready(settings, mode, output_lines, running):
            return 1
        while True:
            drain_output(output_lines, timeout=0.25)
            failed = first_failed_process(running)
            if failed is not None:
                log.error("%s exited unexpectedly with code %s; stopping the others", *failed)
                return max(failed[1] or 1, 1)
    except KeyboardInterrupt:
        log.info("Shutdown requested; stopping services")
        return 0
    finally:
        for process in processes:
            stop_process_tree(process)
        for reader in readers:
            reader.join(timeout=2)
        drain_output(output_lines, timeout=0.05)


def main(arguments: Sequence[str]) -> int:
    if len(arguments) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    settings = load_runtime_settings()
    configure_supervisor_logging(settings)

    command_name = arguments[0]
    if command_name == "message" and len(arguments) >= 4:
        level_name = arguments[1].upper()
        if level_name not in LEVELS_BY_NAME:
            print(f"Unknown log level {level_name}", file=sys.stderr)
            return 2
        logging.getLogger(arguments[2]).log(LEVELS_BY_NAME[level_name], " ".join(arguments[3:]))
        return 0
    if command_name == "step" and "--" in arguments and len(arguments) >= 5:
        separator = list(arguments).index("--")
        component, title = arguments[1], " ".join(arguments[2:separator])
        return run_step(component, title, arguments[separator + 1:])
    if command_name == "serve" and arguments[1] in ("local", "docker"):
        return serve(arguments[1], settings)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
