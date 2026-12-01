"""Model performance status from labelled predictions over a rolling window (decision D3)."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sentinelml.metrics import NOISE_SIGMAS, classification_metrics, metric_standard_error
from sentinelml.project_database import ProjectDatabase
from sentinelml.settings import PerformanceDefaults

UNKNOWN, HEALTHY, WARNING, CRITICAL = "unknown", "healthy", "warning", "critical"


def classify_performance(
    value: float, baseline: float, standard_error: float, warning_drop: float, critical_drop: float,
    previous_consecutive_critical: int, required_consecutive: int,
) -> Dict[str, Any]:
    """Status for one evaluation.

    A drop counts only when it is at least the threshold AND larger than NOISE_SIGMAS standard errors.
    Critical additionally needs `required_consecutive` evaluations in a row that meet the critical rule.
    """
    drop = baseline - value
    significant = drop > NOISE_SIGMAS * standard_error
    if significant and drop >= critical_drop:
        consecutive = previous_consecutive_critical + 1
        status = CRITICAL if consecutive >= required_consecutive else WARNING
    elif significant and drop >= warning_drop:
        consecutive, status = 0, WARNING
    else:
        consecutive, status = 0, HEALTHY
    return {"status": status, "drop": drop, "significant": significant, "consecutive_critical": consecutive}


def evaluate_performance(
    database: ProjectDatabase,
    project: Dict[str, Any],
    model_version: int,
    baseline_metrics: Dict[str, float],
    performance_defaults: PerformanceDefaults,
    batch_number: Optional[int] = None,
) -> Dict[str, Any]:
    """Evaluate the rolling window of labelled predictions for one model version and store the result."""
    project_settings = project["settings"]
    primary_metric = project["primary_metric"]
    since = (datetime.now(timezone.utc) - timedelta(days=performance_defaults.window_days)).isoformat(timespec="seconds")
    window = database.labelled_window(model_version, since, performance_defaults.window_events)
    labelled = len(window)
    previous = database.latest_performance_evaluation(model_version)
    evaluation: Dict[str, Any] = {
        "batch_number": batch_number,
        "model_version": model_version,
        "primary_metric": primary_metric,
        "labelled_events": labelled,
        "window_predictions": performance_defaults.window_events,
        "min_labels": int(project_settings["min_labels_for_performance"]),
        "status": UNKNOWN,
        "consecutive_critical": 0,
        "metrics": {},
    }
    if labelled == 0:
        evaluation["reason"] = "no labelled predictions yet"
        database.insert_performance_evaluation(evaluation)
        return evaluation

    true_labels = [row["label"] for row in window]
    predicted_labels = [row["prediction"] for row in window]
    metrics = classification_metrics(true_labels, predicted_labels, project.get("positive_label"))
    evaluation["metrics"] = metrics
    evaluation["value"] = metrics[primary_metric]
    baseline = baseline_metrics.get(primary_metric)
    evaluation["baseline"] = baseline

    if labelled < evaluation["min_labels"]:
        evaluation["reason"] = f"{labelled} of {evaluation['min_labels']} labels needed"
    elif baseline is None or not math.isfinite(baseline):
        evaluation["reason"] = "no SentinelML-measured baseline for this model version"
    else:
        standard_error = metric_standard_error(true_labels, predicted_labels, primary_metric, project.get("positive_label"))
        previous_consecutive = int(previous["consecutive_critical"]) if previous else 0
        classified = classify_performance(
            evaluation["value"], baseline, standard_error,
            float(project_settings["performance_warning_drop"]), float(project_settings["performance_critical_drop"]),
            previous_consecutive, performance_defaults.critical_consecutive,
        )
        evaluation.update(standard_error=standard_error, **classified)
    database.insert_performance_evaluation(evaluation)
    return evaluation
