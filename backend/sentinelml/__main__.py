"""Command line entry point.

    python -m sentinelml check-config     validate config.env (used by start.sh before anything is installed)
    python -m sentinelml setup            create folders, secrets and database schemas (idempotent)
    python -m sentinelml serve            run the API, monitoring scheduler and maintenance
    python -m sentinelml sandbox-runner   run the sandbox runner (needs access to Docker)
    python -m sentinelml build-sandbox    build the sandbox base image now instead of at the first project
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from typing import Optional, Sequence

from sentinelml.errors import ConfigurationError, SentinelError
from sentinelml.logging_setup import configure_logging
from sentinelml.settings import Settings, load_settings

log = logging.getLogger("sentinelml")
SUPERVISED_ENVIRONMENT_FLAG = "SENTINEL_SUPERVISED"


def _print_fatal(message: str) -> None:
    """Report a failure that happens before logging can be configured, in the standard log format."""
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    for line in message.splitlines():
        print(f"{timestamp} [FATAL] [sentinelml.config] {line}", file=sys.stderr)


def _configure_runtime_logging(settings: Settings) -> None:
    # Under start.sh the supervisor owns the log file, so the child only writes to the terminal.
    configure_logging(settings.logging, write_file=os.environ.get(SUPERVISED_ENVIRONMENT_FLAG) != "1")


def _check_config() -> int:
    settings = load_settings(require_complete=True)
    _configure_runtime_logging(settings)
    log.info("Configuration OK: %s", settings.describe())
    return 0


def _setup() -> int:
    from sentinelml.provisioning import provision_system

    settings = load_settings()
    _configure_runtime_logging(settings)
    provision_system(settings)
    log.info("Setup complete")
    return 0


def _serve() -> int:
    import uvicorn

    from sentinelml.api import create_app
    from sentinelml.provisioning import provision_system

    settings = load_settings()
    _configure_runtime_logging(settings)
    provision_system(settings)
    log.info("Starting API on %s:%d (environment: %s)", settings.network.api_host, settings.network.api_port,
             settings.application.environment)
    uvicorn.run(create_app(settings), host=settings.network.api_host, port=settings.network.api_port, log_config=None,
                access_log=False)
    return 0


def _sandbox_runner() -> int:
    import uvicorn

    from sentinelml.sandbox_runner import create_runner_app

    settings = load_settings()
    _configure_runtime_logging(settings)
    network = settings.network
    log.info("Starting sandbox runner on %s:%d", network.sandbox_runner_host, network.sandbox_runner_port)
    uvicorn.run(create_runner_app(settings), host=network.sandbox_runner_host, port=network.sandbox_runner_port,
                log_config=None, access_log=False)
    return 0


def _build_sandbox() -> int:
    from sentinelml.sandbox_runner import SandboxRunner

    settings = load_settings()
    _configure_runtime_logging(settings)
    runner = SandboxRunner(settings)
    available, detail = runner.docker_status()
    if not available:
        log.warning("Skipping the sandbox image: %s", detail)
        return 0
    log.info("Sandbox base image ready: %s", runner.ensure_base_image())
    return 0


COMMANDS = {"check-config": _check_config, "setup": _setup, "serve": _serve,
            "sandbox-runner": _sandbox_runner, "build-sandbox": _build_sandbox}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="sentinelml", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("command", choices=sorted(COMMANDS))
    command = COMMANDS[parser.parse_args(argv).command]
    try:
        return command()
    except ConfigurationError as error:
        _print_fatal(str(error))
        return 2
    except SentinelError as error:
        log.critical("%s", error)
        return 1
    except Exception:
        log.critical("Unexpected failure", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
