"""Configuration for the independently run demo services."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Network:
    api_base_url: str
    mlflow_tracking_url: str
    model_service_url: str
    model_service_host: str
    model_service_port: int
    demo_traffic_host: str
    demo_traffic_port: int


@dataclass(frozen=True)
class Security:
    mlflow_viewer_username: str
    mlflow_viewer_password: str


@dataclass(frozen=True)
class Demo:
    project_name: str
    requests_per_second: float
    drift_type: str
    concept_shift: float
    batch_size: int
    autostart_traffic: bool
    producer_ids: tuple[str, ...]
    warning_batch_probability: float = 0.2


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    output_dir: Path
    network: Network
    security: Security
    demo: Demo
    control_token: str
    project_id: int
    api_key: str
    mlflow_model_name: str

    @property
    def demo_dir(self) -> Path:
        return self.data_dir / "demo"


def load_settings() -> Settings:
    env = os.environ
    token = env.get("DEMO_CONTROL_TOKEN", "")
    if not token:
        raise ValueError("DEMO_CONTROL_TOKEN must be set")
    rps = float(env.get("DEMO_REQUESTS_PER_SECOND", "20"))
    warning_probability = float(env.get("DEMO_WARNING_BATCH_PROBABILITY", "0.2"))
    if not 0 <= warning_probability <= 1:
        raise ValueError("DEMO_WARNING_BATCH_PROBABILITY must be between 0 and 1")
    shift = float(env.get("DEMO_CONCEPT_SHIFT", "0.8"))
    drift = env.get("DEMO_DRIFT_TYPE", "age")
    producer_ids = tuple(item.strip() for item in env.get(
        "DEMO_PRODUCER_IDS", "adult-model-server-a,adult-model-server-b").split(","))
    if rps <= 0 or not 0 <= shift <= 1:
        raise ValueError("Demo rate must be positive and concept shift between 0 and 1")
    if drift not in ("age", "education", "occupation"):
        raise ValueError("DEMO_DRIFT_TYPE must be age, education or occupation")
    if len(producer_ids) < 2 or len(set(producer_ids)) != len(producer_ids) or any(
        not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", producer_id) for producer_id in producer_ids
    ):
        raise ValueError("DEMO_PRODUCER_IDS must contain at least two unique IDs (letters, digits, dot, underscore, colon or hyphen)")
    return Settings(
        data_dir=Path(env.get("DEMO_DATA_DIR", "data")),
        output_dir=Path(env.get("DEMO_OUTPUT_DIR", "demo-files")),
        network=Network(
            api_base_url=env.get("DEMO_SENTINEL_URL", "http://host.docker.internal:9901").rstrip("/"),
            mlflow_tracking_url=env.get("DEMO_MLFLOW_URL", "http://host.docker.internal:9903").rstrip("/"),
            model_service_url=env.get("DEMO_MODEL_URL", "http://model-service:9904").rstrip("/"),
            model_service_host=env.get("DEMO_MODEL_HOST", "0.0.0.0"),
            model_service_port=int(env.get("DEMO_MODEL_PORT", "9904")),
            demo_traffic_host=env.get("DEMO_TRAFFIC_HOST", "0.0.0.0"),
            demo_traffic_port=int(env.get("DEMO_TRAFFIC_PORT", "9906")),
        ),
        security=Security(
            mlflow_viewer_username=env.get("DEMO_MLFLOW_USERNAME", ""),
            mlflow_viewer_password=env.get("DEMO_MLFLOW_PASSWORD", ""),
        ),
        demo=Demo(
            project_name=env.get("DEMO_PROJECT_NAME", "Adult Income Demo"),
            requests_per_second=rps,
            drift_type=drift,
            concept_shift=shift,
            batch_size=int(env.get("DEMO_BATCH_SIZE", "500")),
            autostart_traffic=env.get("DEMO_AUTOSTART_TRAFFIC", "false").lower() == "true",
            producer_ids=producer_ids,
            warning_batch_probability=warning_probability,
        ),
        control_token=token,
        project_id=int(env.get("DEMO_PROJECT_ID") or "0"),
        api_key=env.get("DEMO_PROJECT_API_KEY", ""),
        mlflow_model_name=env.get("DEMO_MLFLOW_MODEL_NAME", ""),
    )
