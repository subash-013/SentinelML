"""Shared fixtures: isolated settings, a synthetic churn dataset, and fake MLflow/sandbox doubles.

The fakes keep tests fast and Docker-free; the real sandbox and MLflow are exercised by the live runs.
The fake model predicts "yes" exactly when age < 30 and plan == "basic".
"""
from __future__ import annotations

import io
import json
import logging
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sentinelml.api import create_app
from sentinelml.metrics import classification_metrics
from sentinelml.platform import SentinelPlatform
from sentinelml.sandbox_client import SandboxClient, SandboxJob
from sentinelml.settings import Settings, load_settings

ADMIN_PASSWORD = "test-admin-password"
FEATURE_COLUMNS = ["age", "monthly_spend", "city", "plan"]
TARGET = "churn"


def rule_predictions(frame: pd.DataFrame) -> List[str]:
    return np.where((frame["age"] < 30) & (frame["plan"] == "basic"), "yes", "no").tolist()


def make_dataset(rows: int, seed: int = 0, drifted: bool = False, label_noise: float = 0.1) -> pd.DataFrame:
    """Customers; the true label follows the fake model's rule except for `label_noise` of rows."""
    random_generator = np.random.default_rng(seed)
    frame = pd.DataFrame({
        "age": random_generator.normal(52 if drifted else 40, 10, rows).round(),
        "monthly_spend": random_generator.lognormal(3.5, 0.4, rows).round(2),
        "city": random_generator.choice(["north", "south", "east", "west"], rows,
                                        p=[0.1, 0.1, 0.1, 0.7] if drifted else [0.4, 0.3, 0.2, 0.1]),
        "plan": random_generator.choice(["basic", "pro"], rows, p=[0.6, 0.4]),
    })
    labels = np.array(rule_predictions(frame), dtype=object)
    flipped = random_generator.random(rows) < label_noise
    labels[flipped] = np.where(labels[flipped] == "yes", "no", "yes")
    frame[TARGET] = labels
    return frame


def frame_to_csv_bytes(frame: pd.DataFrame) -> bytes:
    return frame.to_csv(index=False).encode("utf-8")


def model_zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("model/MLmodel", "flavors: {}\n")
        archive.writestr("model/model.pkl", b"not really a model")
    return buffer.getvalue()


class ImmediateExecutor:
    """Runs submitted work synchronously so tests are deterministic."""

    def submit(self, function: Callable, *arguments: Any):
        function(*arguments)

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        return None


class FakeRegistry:
    def __init__(self):
        self.versions: Dict[str, int] = {}
        self.aliases: Dict[str, int] = {}
        self.tracking_url = "http://mlflow.test"

    def is_available(self) -> bool:
        return True

    def ensure_viewer_account(self) -> bool:
        return False

    def register_version(self, model_name, experiment_name, model_dir: Path, run_name, params, metrics, tags) -> Tuple[int, str]:
        assert (model_dir / "MLmodel").is_file(), "only MLflow model folders may be registered"
        self.versions[model_name] = self.versions.get(model_name, 0) + 1
        return self.versions[model_name], f"run-{model_name}-{self.versions[model_name]}"

    def set_production_alias(self, model_name: str, version: int) -> None:
        self.aliases[model_name] = version

    def production_version(self, model_name: str) -> Optional[int]:
        return self.aliases.get(model_name)

    def download_version(self, model_name: str, version: int, destination: Path) -> Path:
        model_dir = destination / "model"
        model_dir.mkdir(parents=True, exist_ok=True)
        (model_dir / "MLmodel").write_text(f"version: {version}\n")
        return model_dir

    def version_url(self, model_name: str, version: int) -> str:
        return f"http://mlflow.test/#/models/{model_name}/versions/{version}"

    def model_url(self, model_name: str) -> str:
        return f"http://mlflow.test/#/models/{model_name}"


class FakeSandbox(SandboxClient):
    """Implements the sandbox job contract with the rule model instead of Docker."""

    def __init__(self, settings: Settings):
        super().__init__(settings)
        self.available = True
        self.candidate_gain = 0.1
        self.fail_next_job: Optional[str] = None
        self.jobs: List[Dict[str, Any]] = []

    def status(self) -> Dict[str, Any]:
        return {"available": self.available, "detail": "fake sandbox"}

    def run(self, job: SandboxJob, project_id: int, job_spec, requirements: str, timeout_minutes: int) -> Dict[str, Any]:
        (job.input_dir / "job.json").write_text(json.dumps(job_spec))
        self.jobs.append({"kind": job_spec["kind"], "inputs": sorted(path.name for path in job.input_dir.iterdir())})
        if self.fail_next_job:
            message, self.fail_next_job = self.fail_next_job, None
            from sentinelml.errors import SandboxError
            raise SandboxError(message)
        target, positive_label = job_spec["target_column"], job_spec.get("positive_label")
        if job_spec["kind"] == "reference":
            reference = pd.read_csv(job.input_dir / job_spec["reference_file"])
            predictions = rule_predictions(reference)
            pd.DataFrame({"sentinel_prediction": predictions}).to_csv(job.output_dir / "predictions.csv", index=False)
            return {"metrics": classification_metrics(reference[target].astype(str), predictions, positive_label),
                    "importance": [{"feature": name, "importance_mean": 0.1 / (position + 1), "importance_std": 0.01}
                                   for position, name in enumerate(FEATURE_COLUMNS)]}
        holdout = pd.read_csv(job.input_dir / job_spec["holdout_file"])
        current = classification_metrics(holdout[target].astype(str), rule_predictions(holdout), positive_label)
        candidate = {name: min(1.0, value + self.candidate_gain) for name, value in current.items()}
        (job.output_dir / "candidate_model").mkdir()
        (job.output_dir / "candidate_model" / "MLmodel").write_text("flavors: {}\n")
        baseline_rows = pd.read_csv(job.input_dir / job_spec["baseline_file"])
        pd.DataFrame({"sentinel_prediction": rule_predictions(baseline_rows)}).to_csv(
            job.output_dir / "baseline_predictions.csv", index=False)
        return {"candidate_metrics": candidate, "current_metrics": current,
                "importance": [{"feature": "age", "importance_mean": 0.2, "importance_std": 0.01}]}


@pytest.fixture
def isolated_logging():
    """Undo any root-logger handlers a test installs through configure_logging."""
    root_logger = logging.getLogger()
    original_handlers, original_level = list(root_logger.handlers), root_logger.level
    yield
    for handler in list(root_logger.handlers):
        if handler not in original_handlers:
            root_logger.removeHandler(handler)
            handler.close()
    root_logger.setLevel(original_level)


@pytest.fixture
def settings_factory(tmp_path):
    def build(**overrides: str) -> Settings:
        environment = {
            "SENTINEL_BASE_DIR": str(tmp_path),
            "SENTINEL_DATA_DIR": str(tmp_path / "data"),
            "SENTINEL_DB_DIR": str(tmp_path / "data" / "db"),
            "SENTINEL_LOG_DIR": str(tmp_path / "logs"),
            "SENTINEL_ADMIN_PASSWORD": ADMIN_PASSWORD,
            "SENTINEL_MLFLOW_ENABLED": "true",
            "SENTINEL_RETRAIN_MIN_LABELLED_EVENTS": "200",
            "SENTINEL_RETRAIN_COOLDOWN_BATCHES": "3",
            "SENTINEL_MIN_LABELS_FOR_PERFORMANCE": "200",
            **overrides,
        }
        return load_settings(environ=environment)

    return build


@pytest.fixture
def platform_factory(settings_factory):
    created: List[SentinelPlatform] = []

    def build(**overrides: str) -> SentinelPlatform:
        platform = SentinelPlatform(settings_factory(**overrides))
        platform.registry = FakeRegistry()
        platform.sandbox = FakeSandbox(platform.settings)
        platform.retraining.executor = ImmediateExecutor()
        # Background loops are driven explicitly by the tests.
        platform.scheduler.start = lambda: None
        platform.maintenance.start = lambda: None
        created.append(platform)
        return platform

    yield build
    for platform in created:
        platform.scheduler.executor.shutdown(wait=True)


@pytest.fixture
def platform(platform_factory) -> SentinelPlatform:
    return platform_factory()


@pytest.fixture
def client(platform) -> TestClient:
    with TestClient(create_app(platform.settings, platform=platform)) as test_client:
        login = test_client.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
        assert login.status_code == 200
        yield test_client


def create_project(client: TestClient, name: str = "Churn", reference: Optional[pd.DataFrame] = None,
                   with_model: bool = True, with_script: bool = True, predictions: Optional[List[str]] = None,
                   **form_fields: Any):
    reference = reference if reference is not None else make_dataset(1200, seed=1)
    form = {"name": name, "target_column": TARGET, "primary_metric": "accuracy", "positive_label": "yes", **form_fields}
    files = {"reference_data": ("reference.csv", frame_to_csv_bytes(reference), "text/csv")}
    if with_model:
        files["model"] = ("model.zip", model_zip_bytes(), "application/zip")
    if with_script:
        files["training_script"] = ("train.py", b"def train(training_data, target_column, parameters):\n    return None\n", "text/x-python")
    if predictions is not None:
        files["reference_predictions"] = ("predictions.csv", frame_to_csv_bytes(pd.DataFrame({"prediction": predictions})), "text/csv")
    return client.post("/api/projects", data=form, files=files)


def events_from_frame(frame: pd.DataFrame, model_version: int = 1, prefix: str = "event",
                      predictions: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    predictions = predictions or rule_predictions(frame)
    return [
        {"event_id": f"{prefix}-{position}", "model_version": model_version, "prediction_time": "2026-01-01T10:00:00Z",
         "producer_id": "test-model-gateway",
         "features": {name: (row[name].item() if hasattr(row[name], "item") else row[name]) for name in FEATURE_COLUMNS},
         "prediction": prediction}
        for position, (row, prediction) in enumerate(zip((row for _, row in frame.iterrows()), predictions, strict=False))
    ]


def wait_until(condition: Callable[[], bool], timeout_seconds: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")
