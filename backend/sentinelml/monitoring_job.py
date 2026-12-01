"""One monitoring job: analyse one batch of a project's events against its baseline (flow 5.3)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List

import pandas as pd

from sentinelml.drift_detector import categorical_drift
from sentinelml.performance import evaluate_performance
from sentinelml.schema import frame_from_feature_rows

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

log = logging.getLogger("sentinelml.monitoring")
SEVERITY_TO_STATUS = {"healthy": "healthy", "warning": "warning", "severe": "critical"}


def data_drift_streak_start(recent_statuses: List[tuple], current_batch: int) -> int:
    """First batch of the current unbroken run of non-healthy data drift (newest-first input)."""
    streak_start = current_batch
    for batch_number, status in recent_statuses:
        if status == "healthy":
            break
        streak_start = batch_number
    return streak_start


def run_monitoring_job(platform: "SentinelPlatform", project_id: int, model_version: int, is_partial: bool) -> None:
    project = platform.catalog.get_project(project_id)
    if project is None or project["status"] != "active":
        return
    database = platform.databases.get(project_id)
    project_settings = project["settings"]
    baseline = platform.baselines.get(project, model_version)
    batch_number, events = database.claim_batch(model_version, int(project_settings["batch_size"]))
    if not events:
        return

    features = frame_from_feature_rows([event["features"] for event in events], project["feature_schema"])
    predictions = pd.Series([event["prediction"] for event in events])
    detection = baseline.detector.detect_drift(features, include_distributions=True)
    prediction_drift = categorical_drift(
        baseline.reference_predictions, predictions, float(project_settings["psi_threshold"]),
        float(project_settings["chi_threshold"]), float(project_settings["psi_warning_threshold"]),
    )
    data_status = SEVERITY_TO_STATUS[detection["severity"]]
    prediction_status = SEVERITY_TO_STATUS[prediction_drift["severity"]]
    previous_performance = database.latest_performance_evaluation(model_version)
    performance = evaluate_performance(
        database, project, model_version, baseline.metrics, platform.settings.performance, batch_number
    )
    times = sorted(event["prediction_time"] for event in events)
    database.insert_batch({
        "batch_number": batch_number,
        "model_version": model_version,
        "first_event_time": times[0],
        "last_event_time": times[-1],
        "n_events": len(events),
        "is_partial": is_partial,
        "data_drift_status": data_status,
        "prediction_drift_status": prediction_status,
        "performance_status": performance["status"],
        "global_psi": detection["overall_psi"],
        "js_divergence": detection["js_divergence"],
        "n_drifted": detection["n_drifted"],
        "n_features": detection["n_features"],
        "prediction_psi": prediction_drift["psi"],
        "prediction_p": prediction_drift["p_value"],
        "action": "Pending",
        "payload": _batch_payload(project_settings, detection, prediction_drift, performance, data_status, prediction_status),
    })
    _raise_alerts(platform, project, database, batch_number, detection, data_status, prediction_status,
                  prediction_drift["psi"], performance, previous_performance)

    streak_start = data_drift_streak_start(database.recent_data_drift_statuses(200), batch_number)
    action = platform.retraining.consider(
        project, batch_number, model_version, data_status, performance["status"],
        data_streak_start=streak_start,
        performance_streak_start=database.first_batch_of_performance_streak(model_version) or batch_number,
    )
    database.update_batch_action(batch_number, action)
    log.info(
        "Project %s batch %d (v%d, %d events%s): data drift %s (%d/%d features), prediction drift %s, performance %s; %s",
        project_id, batch_number, model_version, len(events), ", partial" if is_partial else "", data_status,
        detection["n_drifted"], detection["n_features"], prediction_status, performance["status"], action,
    )


def _batch_payload(
    project_settings: Dict[str, Any], detection: Dict[str, Any], prediction_drift: Dict[str, Any],
    performance: Dict[str, Any], data_status: str, prediction_status: str,
) -> Dict[str, Any]:
    return {
        "thresholds": {
            "psi": project_settings["psi_threshold"],
            "psi_warning": min(project_settings["psi_warning_threshold"], project_settings["psi_threshold"]),
            "ks_pvalue": project_settings["ks_threshold"],
            "chi_pvalue": project_settings["chi_threshold"],
            "severe_feature_ratio": project_settings["severe_feature_ratio"],
        },
        "data_drift": {
            "status": data_status,
            "overall_psi": detection["overall_psi"],
            "js_divergence": detection["js_divergence"],
            "n_drifted": detection["n_drifted"],
            "n_features": detection["n_features"],
            "drifted_percent": detection["drift_share"] * 100,
            "drifted_features": detection["drifted_features"],
        },
        "features": detection["drift_scores"],
        "distributions": detection["distributions"],
        "prediction_drift": {
            "status": prediction_status,
            "psi": prediction_drift["psi"],
            "p_value": prediction_drift["p_value"],
            "js_divergence": prediction_drift["js_divergence"],
            "drifted": prediction_drift["drifted"],
            "distribution": prediction_drift["distribution"],
        },
        "performance": {key: performance.get(key) for key in (
            "status", "value", "baseline", "drop", "standard_error", "labelled_events", "min_labels",
            "primary_metric", "metrics", "reason", "consecutive_critical",
        )},
    }


def _raise_alerts(
    platform: "SentinelPlatform", project: Dict[str, Any], database, batch_number: int, detection: Dict[str, Any],
    data_status: str, prediction_status: str, prediction_psi: float, performance: Dict[str, Any],
    previous_performance: Dict[str, Any] | None,
) -> None:
    notifier = platform.notifier
    if data_status != "healthy":
        notifier.alert(
            database, project, "alert", data_status,
            f"{'Critical' if data_status == 'critical' else 'Warning'}: data drift in batch {batch_number}",
            {"drifted_features": ", ".join(detection["drifted_features"]),
             "drifted": f"{detection['n_drifted']} of {detection['n_features']} features",
             "global_psi": round(detection["overall_psi"], 4)},
            batch_number,
        )
    if prediction_status == "critical":
        notifier.alert(
            database, project, "alert", "warning", f"Prediction drift in batch {batch_number} (informational)",
            {"prediction_psi": round(prediction_psi, 4)}, batch_number, notify=False,
        )
    previous_status = previous_performance["status"] if previous_performance else "unknown"
    if performance["status"] in ("warning", "critical") and performance["status"] != previous_status:
        notifier.alert(
            database, project, "alert", performance["status"],
            f"{'Critical' if performance['status'] == 'critical' else 'Warning'}: model performance dropped",
            {"metric": performance["primary_metric"], "value": round(performance["value"], 4),
             "baseline": round(performance["baseline"], 4), "drop": round(performance["drop"], 4),
             "labelled_events": performance["labelled_events"]},
            batch_number,
        )
    elif performance["status"] == "healthy" and previous_status in ("warning", "critical"):
        notifier.alert(database, project, "alert", "info", "Model performance recovered",
                       {"metric": performance["primary_metric"], "value": round(performance["value"], 4)}, batch_number)
