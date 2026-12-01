"""Manual traffic that fits whichever model is deployed: healthy batches with occasional warning batches.

Every time manual traffic starts (and whenever the model service starts serving a different version), the
simulator asks the model service which MLflow version it serves, checks that SentinelML monitors that version,
and previews candidate populations against that version's real baseline with SentinelML's drift-preview API.
Nothing is assumed: only populations that SentinelML itself rates healthy (or warning) are used.
"""
from __future__ import annotations

import logging
import random
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

import pandas as pd
import requests

from demo.dataset import FEATURES

if TYPE_CHECKING:
    from demo.traffic import TrafficGenerator

log = logging.getLogger("demo.profile")
POPULATION_MULTIPLIER = 5
WARNING_SHARES = (0.25, 0.5, 0.75, 1.0)
REQUEST_TIMEOUT_SECONDS = 15
Recipe = List[Tuple[pd.DataFrame, float]]


class ProfileNotReady(RuntimeError):
    """Manual traffic cannot be fitted yet; the message explains what to wait for or fix."""


class LiveProfile:
    """Sends whole batches: healthy most of the time, a warning batch with the configured probability."""

    def __init__(self, model_version: int, batch_size: int, healthy, warning, healthy_source: str,
                 warning_source: Optional[str], warning_probability: float, first_block: int, seed: int = 29):
        self.model_version = model_version
        self.batch_size = batch_size
        self.pools = {"healthy": healthy, "warning": warning}
        self.sources = {"healthy": healthy_source, "warning": warning_source}
        self.warning_probability = warning_probability if warning is not None else 0.0
        self._random = random.Random(seed)
        self._kind = "healthy"
        self._remaining = first_block
        self.blocks = {"healthy": 1, "warning": 0}

    def next_row(self) -> Tuple[Dict[str, Any], str]:
        if self._remaining <= 0:
            self._kind = "warning" if self._random.random() < self.warning_probability else "healthy"
            self._remaining = self.batch_size
            self.blocks[self._kind] += 1
        self._remaining -= 1
        return self.pools[self._kind].next_row()

    def status(self) -> Dict[str, Any]:
        return {"state": "ready", "model_version": self.model_version, "current": self._kind,
                "healthy_source": self.sources["healthy"], "warning_source": self.sources["warning"],
                "warning_probability": self.warning_probability,
                "healthy_batches": self.blocks["healthy"], "warning_batches": self.blocks["warning"]}


def _get(session: requests.Session, url: str, **kwargs: Any) -> Dict[str, Any]:
    try:
        response = session.request(kwargs.pop("method", "GET"), url, timeout=REQUEST_TIMEOUT_SECONDS, **kwargs)
    except requests.RequestException as error:
        raise ProfileNotReady(f"Cannot reach {url.split('/api/')[0]}: {error}") from error
    if response.status_code != 200:
        raise ProfileNotReady(f"{url} returned HTTP {response.status_code}")
    return response.json()


def _population(recipe: Recipe, size: int, seed: int) -> pd.DataFrame:
    parts = []
    for index, (frame, share) in enumerate(recipe):
        count = round(size * share)
        if count:
            parts.append(frame.sample(n=count, replace=count > len(frame), random_state=seed + index))
    return pd.concat(parts, ignore_index=True).sample(frac=1, random_state=seed).reset_index(drop=True)


def candidate_bases(generator: TrafficGenerator) -> Dict[str, pd.DataFrame]:
    """Original pools plus the shifted traffic saved by the staged demo (what a retrained model learned from)."""
    bases = {"original traffic": generator.pools["normal"].frame, "drifted pool": generator.pools["drifted"].frame}
    directory = generator.settings.output_dir / "staged-scenario"
    saved = {stage: directory / f"{stage}.csv" for stage in ("warning", "critical")}
    if all(path.is_file() for path in saved.values()):
        warning, critical = (pd.read_csv(path) for path in saved.values())
        bases["staged demo traffic"] = pd.concat([warning, critical, critical], ignore_index=True)
        bases["staged critical traffic"] = critical
    return bases


def build_profile(generator: TrafficGenerator) -> LiveProfile:
    settings = generator.settings
    session = generator._session
    served = _get(session, f"{settings.network.model_service_url}/health").get("model_version")
    if served is None:
        raise ProfileNotReady("The model service has not loaded a model from MLflow yet.")
    api = f"{settings.network.api_base_url}/api/projects/{settings.project_id}"
    headers = {"X-API-Key": settings.api_key}
    status = _get(session, f"{api}/monitoring-status", headers=headers)
    if status["status"] != "active":
        raise ProfileNotReady("The SentinelML project is not active.")
    if status["deployed_version"] != served or status["baseline_version"] != served:
        raise ProfileNotReady(f"The model service serves v{served}; waiting for SentinelML to monitor it "
                              f"(deployed v{status['deployed_version']}, baseline v{status['baseline_version']}).")
    size = int(status["batch_size"])

    def preview(population: pd.DataFrame) -> Dict[str, Any]:
        sample = population.sample(n=size, replace=size > len(population), random_state=7)
        result = _get(session, f"{api}/drift-preview", method="POST", headers=headers,
                      json={"features": sample[FEATURES].to_dict("records")})
        if result["model_version"] != served:
            raise ProfileNotReady("The monitored model changed while fitting traffic; retrying.")
        return result

    population_size = size * POPULATION_MULTIPLIER
    bases = candidate_bases(generator)
    healthy: Optional[Tuple[float, str, pd.DataFrame]] = None
    for name, frame in bases.items():
        population = _population([(frame, 1.0)], population_size, 11)
        result = preview(population)
        if result["data_drift_status"] == "healthy" and (healthy is None or result["global_psi"] < healthy[0]):
            healthy = (result["global_psi"], name, population)
    if healthy is None:
        raise ProfileNotReady(f"None of the sample populations is healthy for v{served}; run the staged demo and "
                              "retrain, or regenerate the demo pools.")
    _, healthy_name, healthy_population = healthy

    warning_population, warning_name = None, None
    for name, frame in bases.items():
        if name == healthy_name or warning_population is not None:
            continue
        for share in WARNING_SHARES:
            population = _population([(healthy_population, 1 - share), (frame, share)], population_size, 13)
            if preview(population)["data_drift_status"] == "warning":
                warning_population, warning_name = population, f"{healthy_name} + {round(share * 100)}% {name}"
                break

    from demo.traffic import RowPool
    pending = int(status["events"]["pending"]) % size
    profile = LiveProfile(
        served, size, RowPool(healthy_population, 31),
        RowPool(warning_population, 37) if warning_population is not None else None,
        healthy_name, warning_name, settings.demo.warning_batch_probability,
        first_block=size - pending if pending else size,
    )
    log.info("Manual traffic fitted to v%s: healthy from %s; warning batches %s", served, healthy_name,
             f"from {warning_name}" if warning_name else "unavailable (no warning mix found)")
    return profile
