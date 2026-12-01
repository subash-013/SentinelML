"""Reference baselines: one per project model version (features, optional labels, predictions).

Monitoring compares every batch against the baseline of the model version that produced it. Loaded
baselines (with their binned reference distributions) are cached until the baseline or settings change.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from sentinelml.catalog_database import CatalogDatabase
from sentinelml.drift_detector import DriftDetector
from sentinelml.errors import DataPreparationError, NotFoundError
from sentinelml.schema import coerce_frame
from sentinelml.settings import Settings

PREDICTION_COLUMN = "sentinel_prediction"
SOURCE_COLUMN = "sentinel_source"
RESERVED_COLUMNS = (PREDICTION_COLUMN, SOURCE_COLUMN)
DETECTOR_SETTING_NAMES = ("psi_threshold", "psi_warning_threshold", "ks_threshold", "chi_threshold", "severe_feature_ratio")


def label_strings(series: pd.Series) -> pd.Series:
    """Labels as strings; integer-valued floats lose their '.0' so they match labels sent as integers."""
    if pd.api.types.is_float_dtype(series) and series.dropna().apply(float.is_integer).all():
        series = series.astype("Int64")
    return series.astype(str)


def read_csv_file(path: Path, purpose: str) -> pd.DataFrame:
    try:
        return pd.read_csv(path, low_memory=False)
    except (OSError, ValueError, pd.errors.ParserError, pd.errors.EmptyDataError) as error:
        raise DataPreparationError(f"Cannot read {purpose} from {path}: {type(error).__name__}: {error}") from error


def write_baseline_file(
    path: Path, features: pd.DataFrame, schema: List[Dict[str, str]], predictions: pd.Series,
    target_column: str, labels: Optional[pd.Series],
) -> int:
    """Store typed features, labels (when known) and predictions side by side. Returns the row count."""
    baseline = coerce_frame(features.reset_index(drop=True), schema)
    if labels is not None:
        baseline[target_column] = label_strings(labels.reset_index(drop=True))
    baseline[PREDICTION_COLUMN] = label_strings(predictions.reset_index(drop=True))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        baseline.to_csv(path, index=False)
    except OSError as error:
        raise DataPreparationError(f"Cannot write baseline file {path}: {error}") from error
    return len(baseline)


@dataclass
class LoadedBaseline:
    model_version: int
    detector: DriftDetector
    reference_predictions: pd.Series
    metrics: Dict[str, float]
    has_labels: bool
    row_count: int


class BaselineCache:
    def __init__(self, settings: Settings, catalog: CatalogDatabase):
        self.settings = settings
        self.catalog = catalog
        self._cache: Dict[tuple, LoadedBaseline] = {}
        self._lock = threading.Lock()

    def get(self, project: Dict[str, Any], model_version: int) -> LoadedBaseline:
        record = self.catalog.get_baseline(project["id"], model_version)
        if record is None:
            raise NotFoundError(f"Project {project['id']} has no baseline for model version {model_version}")
        detector_settings = {name: project["settings"][name] for name in DETECTOR_SETTING_NAMES}
        cache_key = (project["id"], model_version, record["created_at"], json.dumps(detector_settings, sort_keys=True))
        with self._lock:
            cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        loaded = self._load(project, record, detector_settings)
        with self._lock:
            for stale_key in [key for key in self._cache if key[:2] == cache_key[:2]]:
                del self._cache[stale_key]
            self._cache[cache_key] = loaded
        return loaded

    def _load(self, project: Dict[str, Any], record: Dict[str, Any], detector_settings: Dict[str, Any]) -> LoadedBaseline:
        reference = read_csv_file(Path(record["reference_path"]), f"the baseline of model version {record['model_version']}")
        schema = project["feature_schema"]
        missing = [feature["name"] for feature in schema if feature["name"] not in reference.columns]
        if missing or PREDICTION_COLUMN not in reference.columns:
            raise DataPreparationError(
                f"Baseline file {record['reference_path']} is missing column(s): {', '.join(missing + [PREDICTION_COLUMN])}"
            )
        monitoring = self.settings.monitoring
        detector = DriftDetector(
            coerce_frame(reference, schema),
            threshold_ks=detector_settings["ks_threshold"],
            threshold_psi=detector_settings["psi_threshold"],
            threshold_chi=detector_settings["chi_threshold"],
            psi_warning=detector_settings["psi_warning_threshold"],
            n_bins=monitoring.psi_bins,
            min_category_share=monitoring.min_category_share,
            severe_feature_ratio=detector_settings["severe_feature_ratio"],
            feature_names=[feature["name"] for feature in schema],
        )
        return LoadedBaseline(
            model_version=int(record["model_version"]),
            detector=detector,
            reference_predictions=label_strings(reference[PREDICTION_COLUMN]),
            metrics=record["metrics"],
            has_labels=bool(record["has_labels"]),
            row_count=int(record["row_count"]),
        )

    def invalidate(self, project_id: int) -> None:
        with self._lock:
            for key in [key for key in self._cache if key[0] == project_id]:
                del self._cache[key]
