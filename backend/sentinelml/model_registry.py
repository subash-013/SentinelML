"""Integration with an independently managed MLflow server."""
from __future__ import annotations

import logging
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from sentinelml.errors import RegistryError
from sentinelml.logging_setup import route_through_root_logger
from sentinelml.settings import Settings

os.environ.setdefault("MLFLOW_ENABLE_SYSTEM_METRICS_LOGGING", "false")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
os.environ.setdefault("GIT_PYTHON_REFRESH", "quiet")
os.environ.setdefault("MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT", "true")
os.environ.setdefault("MLFLOW_PRINT_MODEL_URLS_ON_CREATION", "false")
# MLflow's defaults (120 s timeout, several retries with backoff) would stall API requests when MLflow is down.
os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "15")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "2")

PRODUCTION_ALIAS = "production"
MODEL_ARTIFACT_PATH = "model"
HEALTH_TIMEOUT_SECONDS = 3
log = logging.getLogger("sentinelml.registry")


def registered_model_name(project_slug: str) -> str:
    return f"sentinelml-{project_slug}"


class ModelRegistry:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.tracking_url = settings.network.mlflow_tracking_url
        self._lock = threading.Lock()
        self._configured = False

    # ----- connection -----
    def _mlflow(self):
        if not self.settings.mlflow_enabled:
            raise RegistryError("MLflow integration is disabled; enable SENTINEL_MLFLOW_ENABLED to use model registry features")
        import mlflow

        with self._lock:
            if not self._configured:
                route_through_root_logger("mlflow")
                security = self.settings.security
                os.environ["MLFLOW_TRACKING_USERNAME"] = security.mlflow_admin_username
                os.environ["MLFLOW_TRACKING_PASSWORD"] = security.mlflow_admin_password
                mlflow.set_tracking_uri(self.tracking_url)
                self._configured = True
        return mlflow

    def _client(self):
        return self._mlflow().MlflowClient()

    def is_available(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.tracking_url}/health", timeout=HEALTH_TIMEOUT_SECONDS) as response:
                return response.status == 200
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            return False

    # ----- registration -----
    def register_version(
        self, model_name: str, experiment_name: str, model_dir: Path, run_name: str,
        params: Dict[str, Any], metrics: Dict[str, float], tags: Dict[str, str],
    ) -> Tuple[int, str]:
        """Log an MLflow model folder as a run artifact and register it. Returns (version, run_id)."""
        if not (model_dir / "MLmodel").is_file():
            raise RegistryError(f"{model_dir} is not an MLflow model folder (no MLmodel file)")
        try:
            client = self._client()
            experiment = client.get_experiment_by_name(experiment_name)
            experiment_id = experiment.experiment_id if experiment else client.create_experiment(experiment_name)
            run = client.create_run(experiment_id, run_name=run_name, tags=tags)
            run_id = run.info.run_id
            for name, value in params.items():
                client.log_param(run_id, name, str(value)[:500])
            for name, value in metrics.items():
                if value is not None:
                    client.log_metric(run_id, name, float(value))
            client.log_artifacts(run_id, str(model_dir), MODEL_ARTIFACT_PATH)
            client.set_terminated(run_id)
            try:
                client.get_registered_model(model_name)
            except Exception:
                client.create_registered_model(model_name, description="Registered by SentinelML")
            version = client.create_model_version(
                model_name, source=f"runs:/{run_id}/{MODEL_ARTIFACT_PATH}", run_id=run_id
            )
        except RegistryError:
            raise
        except Exception as error:
            raise RegistryError(f"Cannot register {model_dir} as a version of MLflow model '{model_name}': {error}") from error
        log.info("Registered %s version %s (run %s)", model_name, version.version, run_id)
        return int(version.version), run_id

    def set_production_alias(self, model_name: str, version: int) -> None:
        try:
            self._client().set_registered_model_alias(model_name, PRODUCTION_ALIAS, str(version))
        except Exception as error:
            raise RegistryError(f"Cannot point the '{PRODUCTION_ALIAS}' alias of '{model_name}' to version {version}: {error}") from error
        log.info("MLflow alias %s@%s -> version %s", model_name, PRODUCTION_ALIAS, version)

    def production_version(self, model_name: str) -> Optional[int]:
        try:
            return int(self._client().get_model_version_by_alias(model_name, PRODUCTION_ALIAS).version)
        except Exception as error:
            log.debug("No production alias for %s: %s", model_name, error)
            return None

    def download_version(self, model_name: str, version: int, destination: Path) -> Path:
        """Download a registered version's MLflow model folder; returns the folder containing MLmodel."""
        try:
            destination.mkdir(parents=True, exist_ok=True)
            local_path = Path(self._mlflow().artifacts.download_artifacts(
                artifact_uri=f"models:/{model_name}/{version}", dst_path=str(destination)
            ))
        except Exception as error:
            raise RegistryError(f"Cannot download {model_name} version {version} from MLflow: {error}") from error
        model_folder = next((path.parent for path in local_path.rglob("MLmodel")), None)
        if model_folder is None:
            raise RegistryError(f"Downloaded {model_name} version {version} contains no MLmodel file")
        return model_folder

    # ----- links -----
    def version_url(self, model_name: str, version: int) -> str:
        return f"{self.settings.network.mlflow_public_url}/#/models/{urllib.parse.quote(model_name)}/versions/{version}"

    def model_url(self, model_name: str) -> str:
        return f"{self.settings.network.mlflow_public_url}/#/models/{urllib.parse.quote(model_name)}"
