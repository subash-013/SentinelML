"""Demo entry point.

    python -m demo setup           prepare files for manual project creation
    python -m demo model-service   run the demo model service (predictions + monitoring copies + deployments)
    python -m demo traffic         run traffic and prepare labels for manual upload
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from typing import Optional, Sequence

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

from demo.errors import DataPreparationError, DependencyError
from demo.logging_setup import configure_logging
from demo.settings import Settings, load_settings

log = logging.getLogger("demo")


def _setup(settings: Settings) -> int:
    from demo.setup_demo import run_demo_setup

    run_demo_setup(settings)
    return 0


def _model_service(settings: Settings) -> int:
    import uvicorn

    from demo.model_service import create_model_service_app

    network = settings.network
    log.info("Starting demo model service on %s:%d", network.model_service_host, network.model_service_port)
    uvicorn.run(create_model_service_app(settings), host=network.model_service_host, port=network.model_service_port,
                log_config=None, access_log=False)
    return 0


def _traffic(settings: Settings) -> int:
    import uvicorn

    from demo.traffic import create_traffic_app

    network = settings.network
    log.info("Starting demo traffic on %s:%d", network.demo_traffic_host, network.demo_traffic_port)
    uvicorn.run(create_traffic_app(settings), host=network.demo_traffic_host, port=network.demo_traffic_port,
                log_config=None, access_log=False)
    return 0


COMMANDS = {"setup": _setup, "model-service": _model_service, "traffic": _traffic}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="demo", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("command", choices=sorted(COMMANDS))
    command_name = parser.parse_args(argv).command
    try:
        configure_logging(command_name)
    except (OSError, ValueError) as error:
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        print(f"{timestamp} [FATAL] [demo.config] Cannot configure demo logging: {error}", file=sys.stderr)
        return 2
    try:
        settings = load_settings()
        return COMMANDS[command_name](settings)
    except ValueError as error:
        log.error("%s", error)
        return 2
    except (DataPreparationError, DependencyError) as error:
        log.critical("%s", error)
        return 1
    except Exception:
        log.critical("Unexpected failure", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
