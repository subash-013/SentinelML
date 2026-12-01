"""Simulated requests and a local CSV of labels for manual upload."""
from __future__ import annotations

import csv
import hmac
import logging
import math
import random
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, Response
from demo.settings import Settings

from demo.dataset import FEATURES, TARGET, DemoFiles
from demo.live_profile import LiveProfile, ProfileNotReady, build_profile
from demo.scenario import StagedScenario

log = logging.getLogger("demo.traffic")
REQUEST_TIMEOUT_SECONDS = 10
ERROR_PAUSE_SECONDS = 2
PROFILE_RETRY_SECONDS = 3


class RowPool:
    """Endless shuffled stream of rows; every row is used once before any repeats."""

    def __init__(self, frame: pd.DataFrame, seed: int):
        self.frame = frame.reset_index(drop=True)
        self.random_generator = random.Random(seed)
        self._order: List[int] = []

    def next_row(self) -> Tuple[Dict[str, Any], str]:
        if not self._order:
            self._order = list(range(len(self.frame)))
            self.random_generator.shuffle(self._order)
        row = self.frame.iloc[self._order.pop()]
        features = {name: (None if isinstance(row[name], float) and math.isnan(row[name]) else
                           (float(row[name]) if isinstance(row[name], (int, float)) else str(row[name])))
                    for name in FEATURES}
        return features, str(row[TARGET])


class TrafficGenerator:
    def __init__(self, settings: Settings):
        if settings.project_id <= 0:
            raise ValueError("Set DEMO_PROJECT_ID after creating the project")
        self.settings = settings
        files = DemoFiles.from_settings(settings)
        self.pools = {"normal": RowPool(pd.read_csv(files.normal_pool), 11),
                      "drifted": RowPool(pd.read_csv(files.drifted_pool), 13)}
        self.running = False
        self.drift_injected = False
        self.counters = {"sent": 0, "errors": 0, "labels_recorded": 0}
        self.last_error: Optional[str] = None
        self.model_version: Optional[int] = None
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._control_lock = threading.Lock()
        self.scenario: Optional[StagedScenario] = None
        self.profile: Optional[LiveProfile] = None
        self.profile_state = "Fitted to the deployed model when manual traffic starts."
        self._session = requests.Session()
        settings.output_dir.mkdir(parents=True, exist_ok=True)
        self.labels_path = settings.output_dir / f"labels-project-{settings.project_id}.csv"

    def start_background_threads(self) -> None:
        threading.Thread(target=self._send_forever, name="traffic-sender", daemon=True).start()
        if self.settings.demo.autostart_traffic:
            self.running = True

    def status(self) -> Dict[str, Any]:
        return {"running": self.running, "drift_injected": self.drift_injected,
                "requests_per_second": self.settings.demo.requests_per_second, **self.counters,
                "labels_file": self.labels_path.name, "model_version": self.model_version,
                "last_error": self.last_error,
                "traffic_profile": self.profile.status() if self.profile else {"state": "pending", "message": self.profile_state},
                "scenario": self.scenario.status() if self.scenario else None,
                "saved_scenario": (self.settings.output_dir / "staged-scenario" / "manifest.json").is_file()}

    def control(self, action: str) -> None:
        with self._control_lock:
            active = self.scenario is not None and self.scenario.active
            if active and action != "stop":
                raise HTTPException(status_code=409, detail="Stop the staged demo before changing traffic controls")
            if action in ("start", "start-scenario") and not self.running:
                self._forget_labels_of_previous_project()
            if action == "start-scenario":
                if self.running:
                    raise HTTPException(status_code=409, detail="Stop manual traffic before starting the staged demo")
                self.scenario = StagedScenario(self)
                self.running = True
                threading.Thread(target=self.scenario.run, name="staged-demo", daemon=True).start()
            elif action == "start":
                self.profile = None  # refit to whichever model is deployed now
                self.profile_state = "Checking the deployed model and fitting traffic to its baseline."
                self.running = True
            elif action == "stop":
                self.running = False
                if active:
                    self.scenario.cancelled.set()
            elif action == "inject-drift":
                self.drift_injected = True
            elif action == "reset-drift":
                self.drift_injected = False
            elif action == "clear-labels":
                with self._lock:
                    self.labels_path.unlink(missing_ok=True)
                    self.counters["labels_recorded"] = 0
                log.info("Cleared %s; labels are recorded again from the next prediction", self.labels_path.name)
            else:
                raise HTTPException(status_code=404, detail=f"Unknown action {action}")

    def _forget_labels_of_previous_project(self) -> None:
        """The labels file outlives SentinelML resets; drop it once the project has received no events."""
        if not self.labels_path.is_file():
            return
        try:
            response = self._session.get(
                f"{self.settings.network.api_base_url}/api/projects/{self.settings.project_id}/monitoring-status",
                headers={"X-API-Key": self.settings.api_key}, timeout=10)
            received = response.json()["events"]["received_total"] if response.status_code == 200 else None
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            log.warning("Cannot check whether %s is stale: %s", self.labels_path.name, error)
            return
        if received == 0:
            with self._lock:
                self.labels_path.unlink(missing_ok=True)
                self.counters["labels_recorded"] = 0
            log.info("SentinelML project has no events; removed stale %s", self.labels_path.name)

    def _send_forever(self) -> None:
        interval = 1.0 / self.settings.demo.requests_per_second
        next_send = time.monotonic()
        while True:
            if not self.running or (self.scenario is not None and self.scenario.active):
                time.sleep(0.2)
                next_send = time.monotonic()
                continue
            if not self.drift_injected and not self._profile_ready():
                time.sleep(PROFILE_RETRY_SECONDS)
                next_send = time.monotonic()
                continue
            next_send += interval
            self._send_one()
            time.sleep(max(0.0, next_send - time.monotonic()))

    def _profile_ready(self) -> bool:
        """Fit manual traffic to the served model; refit when the model service starts serving another version."""
        if self.profile is not None and (self.model_version is None or self.model_version == self.profile.model_version):
            return True
        if self.profile is not None:
            log.info("Model service now serves v%s; refitting manual traffic", self.model_version)
            self.profile_state = f"Model service now serves v{self.model_version}; refitting traffic to it."
            self.profile = None
        try:
            self.profile = build_profile(self)
        except ProfileNotReady as error:
            self.profile_state = str(error)
            return False
        except (requests.RequestException, KeyError, TypeError, ValueError, OSError) as error:
            log.exception("Fitting manual traffic failed")
            self.profile_state = f"Fitting traffic failed: {error}"
            return False
        return True

    def _send_one(self, sample: Optional[Tuple[Dict[str, Any], str]] = None) -> bool:
        with self._send_lock:
            if sample is None and self.scenario is not None and self.scenario.active:
                return True
            if sample is None:
                sample = (self.profile.next_row() if self.profile is not None and not self.drift_injected
                          else self.pools["drifted" if self.drift_injected else "normal"].next_row())
            return self._send_sample(sample)

    def _send_sample(self, sample: Tuple[Dict[str, Any], str]) -> bool:
        features, true_label = sample
        event_id = uuid.uuid4().hex
        try:
            response = self._session.post(f"{self.settings.network.model_service_url}/predict",
                                          json={"event_id": event_id, "features": features}, timeout=REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
            self.model_version = response.json().get("model_version")
        except requests.RequestException as error:
            self.counters["errors"] += 1
            self.last_error = f"Model service: {error}"
            time.sleep(ERROR_PAUSE_SECONDS)
            return False
        self.counters["sent"] += 1
        self.last_error = None
        try:
            with self._lock:
                is_new = not self.labels_path.exists() or self.labels_path.stat().st_size == 0
                with self.labels_path.open("a", encoding="utf-8", newline="") as output:
                    writer = csv.writer(output)
                    if is_new:
                        writer.writerow(["event_id", "correct_label"])
                    writer.writerow([event_id, true_label])
            self.counters["labels_recorded"] += 1
        except OSError as error:
            self.running = False
            self.last_error = f"Cannot record label for {event_id}: {error}"
            log.error("%s; traffic stopped", self.last_error)
            return False
        return True


def create_traffic_app(settings: Settings) -> FastAPI:
    generator = TrafficGenerator(settings)
    token = settings.control_token

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        generator.start_background_threads()
        yield

    app = FastAPI(title="Demo traffic", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.get("/", response_class=HTMLResponse)
    def controls() -> str:
        return Path(__file__).with_name("controls.html").read_text(encoding="utf-8")

    def check_token(presented: Optional[str]) -> None:
        if not presented or not hmac.compare_digest(presented, token):
            raise HTTPException(status_code=401, detail="Invalid demo token")

    @app.get("/status")
    def status(x_demo_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        check_token(x_demo_token)
        return generator.status()

    @app.get("/labels")
    def download_labels(x_demo_token: Optional[str] = Header(default=None)):
        check_token(x_demo_token)
        with generator._lock:
            if not generator.labels_path.is_file():
                raise HTTPException(status_code=404, detail="No labels recorded yet")
            content = generator.labels_path.read_bytes()
        return Response(content, media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{generator.labels_path.name}"'})

    @app.post("/{action}")
    def control(action: str, x_demo_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        check_token(x_demo_token)
        generator.control(action)
        log.info("Demo traffic: %s", action)
        return generator.status()

    return app
