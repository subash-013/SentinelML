"""Demo model service: the stand-in for a user's production model server.

- Serves POST /predict with the model behind the MLflow alias `production` (read with the viewer account).
- After answering, sends a copy of every prediction to SentinelML in the background, batched and retried;
  monitoring never slows down or breaks predictions.
- Watches the alias; when it moves (approval or rollback) it loads the new version, swaps it in atomically
  and reports the deployment to SentinelML.
"""
from __future__ import annotations

import itertools
import logging
import os
import queue
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from demo.settings import Settings

from demo.dataset import FEATURES, NUMERICAL_FEATURES

log = logging.getLogger("demo.model_service")
ALIAS_POLL_SECONDS = 10
SEND_BATCH_SIZE = 200
SEND_INTERVAL_SECONDS = 0.5
MAX_BUFFERED_EVENTS = 20000
MAX_RETRY_DELAY_SECONDS = 30
REQUEST_TIMEOUT_SECONDS = 15


class PredictionRequest(BaseModel):
    features: Dict[str, Any]
    event_id: Optional[str] = Field(default=None, max_length=128)


class LoadedModel:
    def __init__(self, version: int, pyfunc_model: Any):
        self.version = version
        self.pyfunc_model = pyfunc_model


class EventSender:
    """Buffers prediction events and delivers them to SentinelML in batches, retrying with backoff."""

    def __init__(self, ingest_url: str, api_key: str):
        self.ingest_url = ingest_url
        self.api_key = api_key
        self.buffer: "queue.Queue[Dict[str, Any]]" = queue.Queue(maxsize=MAX_BUFFERED_EVENTS)
        self.counters = {"sent": 0, "rejected": 0, "duplicates": 0, "dropped_buffer_full": 0, "delivery_failures": 0}
        self.last_error: Optional[str] = None
        threading.Thread(target=self._deliver_forever, name="event-sender", daemon=True).start()

    def enqueue(self, event: Dict[str, Any]) -> None:
        try:
            self.buffer.put_nowait(event)
        except queue.Full:
            self.counters["dropped_buffer_full"] += 1
            if self.counters["dropped_buffer_full"] % 1000 == 1:
                log.error("Event buffer full (%d events): monitoring copies are being dropped", MAX_BUFFERED_EVENTS)

    def _take_batch(self) -> List[Dict[str, Any]]:
        batch = [self.buffer.get()]
        while len(batch) < SEND_BATCH_SIZE:
            try:
                batch.append(self.buffer.get_nowait())
            except queue.Empty:
                break
        return batch

    def _deliver_forever(self) -> None:
        while True:
            batch = self._take_batch()
            retry_delay = 1.0
            while not self._deliver(batch):
                time.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, MAX_RETRY_DELAY_SECONDS)
            time.sleep(SEND_INTERVAL_SECONDS)

    def _deliver(self, batch: List[Dict[str, Any]]) -> bool:
        try:
            response = requests.post(self.ingest_url, json={"events": batch}, headers={"X-API-Key": self.api_key},
                                     timeout=REQUEST_TIMEOUT_SECONDS)
        except requests.RequestException as error:
            self._record_failure(f"SentinelML unreachable: {error}")
            return False
        if response.status_code in (401, 409, 422):
            # Not retryable: wrong key, project not accepting, or malformed request. Keep the evidence and move on.
            self._record_failure(f"HTTP {response.status_code}: {response.text[:300]}")
            self.counters["rejected"] += len(batch)
            return True
        if response.status_code != 200:
            self._record_failure(f"HTTP {response.status_code}: {response.text[:300]}")
            return False
        report = response.json()
        self.counters["sent"] += report["accepted"]
        self.counters["duplicates"] += report["duplicates"]
        if report["rejected"]:
            self.counters["rejected"] += len(report["rejected"])
            log.warning("SentinelML rejected %d event(s); first reason: %s", len(report["rejected"]), report["rejected"][0]["reason"])
        return True

    def _record_failure(self, message: str) -> None:
        self.counters["delivery_failures"] += 1
        if message != self.last_error:
            log.warning("Event delivery to SentinelML failed: %s", message)
        self.last_error = message


class ModelService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.model: Optional[LoadedModel] = None
        self.sender: Optional[EventSender] = None
        self.credentials: Optional[Dict[str, Any]] = None
        self.last_error: Optional[str] = None
        self.reported_version: Optional[int] = None
        self.failed_version: Optional[int] = None
        self._mlflow = None
        if len(set(settings.demo.producer_ids)) != len(settings.demo.producer_ids):
            raise ValueError("Gateway producer IDs must be unique")
        self._producer_ids = settings.demo.producer_ids
        self._producer_sequence = itertools.cycle(self._producer_ids)
        self._producer_lock = threading.Lock()

    def _next_producer_id(self) -> str:
        with self._producer_lock:
            return next(self._producer_sequence)

    def start(self) -> None:
        threading.Thread(target=self._watch_alias_forever, name="alias-watcher", daemon=True).start()

    def _mlflow_module(self):
        if self._mlflow is None:
            os.environ["MLFLOW_TRACKING_USERNAME"] = self.settings.security.mlflow_viewer_username
            os.environ["MLFLOW_TRACKING_PASSWORD"] = self.settings.security.mlflow_viewer_password
            os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "30")
            import mlflow

            mlflow.set_tracking_uri(self.settings.network.mlflow_tracking_url)
            self._mlflow = mlflow
        return self._mlflow

    def _watch_alias_forever(self) -> None:
        self.credentials = {"project_id": self.settings.project_id, "api_key": self.settings.api_key,
                            "mlflow_model_name": self.settings.mlflow_model_name}
        project_id = self.credentials["project_id"]
        self.sender = EventSender(f"{self.settings.network.api_base_url}/api/projects/{project_id}/events",
                                  self.credentials["api_key"])
        while True:
            try:
                self._sync_with_alias()
            except Exception as error:
                if str(error) != self.last_error:
                    log.warning("Checking the production alias failed: %s", error)
                self.last_error = str(error)
            time.sleep(ALIAS_POLL_SECONDS)

    def _sync_with_alias(self) -> None:
        mlflow = self._mlflow_module()
        model_name = self.credentials["mlflow_model_name"]
        alias_version = int(mlflow.MlflowClient().get_model_version_by_alias(model_name, "production").version)
        if self.model is None or self.model.version != alias_version:
            if self.failed_version == alias_version:
                return
            log.info("Production alias points to v%d; loading it", alias_version)
            try:
                loaded = mlflow.pyfunc.load_model(f"models:/{model_name}/{alias_version}")
            except Exception as error:
                self.failed_version = alias_version
                self._report_deployment(alias_version, "failed", f"Model load failed: {error}"[:900])
                raise
            self.model = LoadedModel(alias_version, loaded)
            self.last_error = None
            log.info("Now serving v%d", alias_version)
        if self.reported_version != self.model.version:
            self._report_deployment(self.model.version, "deployed", "Loaded from MLflow by the demo model service")
            self.reported_version = self.model.version

    def _report_deployment(self, version: int, status: str, detail: str) -> None:
        url = f"{self.settings.network.api_base_url}/api/projects/{self.credentials['project_id']}/deployments"
        response = requests.post(url, json={"model_version": version, "status": status, "detail": detail},
                                 headers={"X-API-Key": self.credentials["api_key"]}, timeout=REQUEST_TIMEOUT_SECONDS)
        if response.status_code != 200:
            raise RuntimeError(f"SentinelML did not accept the deployment report: HTTP {response.status_code} {response.text[:300]}")

    def predict(self, request: PredictionRequest) -> Dict[str, Any]:
        model = self.model
        if model is None or self.sender is None:
            raise HTTPException(status_code=503, detail="No model loaded yet")
        missing = [name for name in FEATURES if name not in request.features]
        if missing:
            raise HTTPException(status_code=422, detail=f"Missing feature(s): {', '.join(missing)}")
        row = {name: request.features[name] for name in FEATURES}
        frame = pd.DataFrame([row])
        frame[NUMERICAL_FEATURES] = frame[NUMERICAL_FEATURES].astype(float)
        prediction = str(model.pyfunc_model.predict(frame)[0])
        event_id = request.event_id or uuid.uuid4().hex
        producer_id = self._next_producer_id()
        self.sender.enqueue({
            "event_id": event_id, "model_version": model.version,
            "producer_id": producer_id,
            "prediction_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "features": row, "prediction": prediction,
        })
        return {"event_id": event_id, "prediction": prediction, "model_version": model.version,
                "producer_id": producer_id}

    def health(self) -> Dict[str, Any]:
        return {
            "status": "ok" if self.model else "loading",
            "model_version": self.model.version if self.model else None,
            "producer_ids": list(self._producer_ids),
            "events": dict(self.sender.counters, buffered=self.sender.buffer.qsize(), last_error=self.sender.last_error)
            if self.sender else None,
            "last_error": self.last_error,
        }


def create_model_service_app(settings: Settings) -> FastAPI:
    if settings.project_id <= 0 or not settings.api_key or not settings.mlflow_model_name:
        raise ValueError("Set DEMO_PROJECT_ID, DEMO_PROJECT_API_KEY and DEMO_MLFLOW_MODEL_NAME after creating the project")
    service = ModelService(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        service.start()
        yield

    app = FastAPI(title="Demo model service (Adult income)", lifespan=lifespan)

    @app.post("/predict")
    def predict(request: PredictionRequest) -> Dict[str, Any]:
        return service.predict(request)

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return service.health()

    return app
