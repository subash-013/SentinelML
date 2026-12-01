"""Builds the JSON views behind the per-project dashboard sections (section 8 of the architecture doc)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sentinelml.errors import NotFoundError
from sentinelml.ingestion import storage_usage
from sentinelml.metrics import classification_metrics

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

IMPORTANCE_DROP_THRESHOLD = 0.001
STATUS_RANK = {"unknown": 0, "healthy": 1, "warning": 2, "critical": 3}
OPERATIONAL_LABELS = {"draft": "Setting up", "paused": "Paused", "failed": "Failed", "archived": "Archived"}


def project_overview(platform: "SentinelPlatform", project: Dict[str, Any]) -> Dict[str, Any]:
    model_name = project["mlflow_model_name"]
    return {
        **{key: project[key] for key in (
            "id", "name", "slug", "description", "status", "status_reason", "target_column", "label_values",
            "positive_label", "primary_metric", "feature_schema", "settings", "training_parameters",
            "api_key_prefix", "deployed_version", "baseline_version", "created_at", "updated_at",
        )},
        "has_model": bool(project["has_model"]),
        "has_training_script": bool(project["has_training_script"]),
        "mlflow": {"model_name": model_name, "model_url": platform.registry.model_url(model_name)} if model_name else None,
    }


def _feature_types(project: Dict[str, Any]) -> Dict[str, str]:
    return {feature["name"]: feature["type"] for feature in project["feature_schema"]}


def _overall_status(project: Dict[str, Any], latest_batch, performance, last_event_at, no_data_hours) -> str:
    if project["status"] != "active":
        return OPERATIONAL_LABELS.get(project["status"], project["status"].title())
    if latest_batch is None:
        return "Waiting for data"
    if last_event_at and datetime.now(timezone.utc) - datetime.fromisoformat(last_event_at) > timedelta(hours=no_data_hours):
        return "No data"
    statuses = [latest_batch["data_drift_status"], performance["status"] if performance else "unknown"]
    worst = max(statuses, key=lambda status: STATUS_RANK.get(status, 0))
    return {"critical": "Critical", "warning": "Warning"}.get(worst, "Healthy")


def project_summary(platform: "SentinelPlatform", project: Dict[str, Any]) -> Dict[str, Any]:
    database = platform.databases.get(project["id"])
    latest_batch = database.latest_batch()
    events = database.event_counts()
    performance = (
        database.latest_performance_evaluation(project["baseline_version"]) if project["baseline_version"] else None
    )
    versions = platform.catalog.list_model_versions(project["id"])
    latest_request = platform.catalog.latest_retraining_request(project["id"])
    last_event = events["last_received_at"]
    no_data_hours = platform.settings.monitoring.no_data_alert_hours
    data_status = ("waiting" if not last_event else "stale"
                   if datetime.now(timezone.utc) - datetime.fromisoformat(last_event) > timedelta(hours=no_data_hours)
                   else "receiving")
    return {
        "project": project_overview(platform, project),
        "overall_status": _overall_status(project, latest_batch, performance, events["last_received_at"],
                                          platform.settings.monitoring.no_data_alert_hours),
        "production_data": {"status": data_status, "last_received_at": last_event, "stale_after_hours": no_data_hours},
        "data_drift": {
            "status": latest_batch["data_drift_status"] if latest_batch else "unknown",
            "n_drifted": latest_batch["n_drifted"] if latest_batch else None,
            "n_features": latest_batch["n_features"] if latest_batch else len(project["feature_schema"]),
            "global_psi": latest_batch["global_psi"] if latest_batch else None,
        },
        "prediction_drift": {
            "status": latest_batch["prediction_drift_status"] if latest_batch else "unknown",
            "psi": latest_batch["prediction_psi"] if latest_batch else None,
        },
        "performance": _performance_view(performance, project),
        "latest_batch": latest_batch,
        "batches": database.batch_counts(),
        "events": {**events, "storage": storage_usage(database, platform.settings.retention.project_storage_cap_bytes)},
        "scheduler": platform.scheduler.project_state(project["id"]),
        "pending_approval": next((record["version"] for record in versions if record["approval_status"] == "pending"), None),
        "awaiting_deployment": next((record["version"] for record in versions if record["deployment_status"] == "awaiting"), None),
        "retraining": latest_request,
    }


def traffic_view(platform: "SentinelPlatform", project: Dict[str, Any]) -> Dict[str, Any]:
    end = datetime.now(timezone.utc).replace(microsecond=0)
    start = end - timedelta(hours=1)
    traffic = platform.databases.get(project["id"]).traffic_counts(start.isoformat(), end.isoformat())
    counts = {row["bucket"]: row["events"] for row in traffic["buckets"]}
    last_received_at = traffic["last_received_at"]
    return {
        "start": start.isoformat(), "end": end.isoformat(), "last_received_at": last_received_at,
        "receiving": bool(last_received_at and datetime.fromisoformat(last_received_at) >= end - timedelta(seconds=60)),
        "points": [
            {"timestamp": (start + timedelta(minutes=minute)).isoformat(), "events": counts.get(minute, 0)}
            for minute in range(60)
        ],
    }


def _performance_view(evaluation: Optional[Dict[str, Any]], project: Dict[str, Any]) -> Dict[str, Any]:
    if evaluation is None:
        return {"status": "unknown", "primary_metric": project["primary_metric"], "labelled_events": 0,
                "min_labels": project["settings"]["min_labels_for_performance"], "reason": "no evaluation yet"}
    reason = None
    if evaluation["status"] == "unknown":
        if evaluation["labelled_events"] < project["settings"]["min_labels_for_performance"]:
            reason = f"{evaluation['labelled_events']} of {project['settings']['min_labels_for_performance']} labels needed"
        elif evaluation["baseline"] is None:
            reason = "no SentinelML-measured baseline"
    return {
        "status": evaluation["status"], "primary_metric": evaluation["primary_metric"], "value": evaluation["value"],
        "baseline": evaluation["baseline"], "drop": evaluation["drop_value"], "standard_error": evaluation["standard_error"],
        "labelled_events": evaluation["labelled_events"], "min_labels": project["settings"]["min_labels_for_performance"],
        "metrics": evaluation["metrics"], "evaluated_at": evaluation["evaluated_at"], "model_version": evaluation["model_version"],
        "consecutive_critical": evaluation["consecutive_critical"], "reason": reason,
    }


def global_charts(platform: "SentinelPlatform", project: Dict[str, Any], limit: int) -> Dict[str, Any]:
    database = platform.databases.get(project["id"])
    series = database.batch_series(limit)
    coverage = database.label_coverage_by_batch([point["batch_number"] for point in series])
    settings = project["settings"]
    return {
        "thresholds": {
            "psi": settings["psi_threshold"], "psi_warning": min(settings["psi_warning_threshold"], settings["psi_threshold"]),
            "performance_warning_drop": settings["performance_warning_drop"],
            "performance_critical_drop": settings["performance_critical_drop"],
        },
        "data_drift": [
            {"batch": point["batch_number"], "value": point["global_psi"], "status": point["data_drift_status"],
             "model_version": point["model_version"], "is_partial": bool(point["is_partial"])}
            for point in series
        ],
        "prediction_drift": [
            {"batch": point["batch_number"], "value": point["prediction_psi"], "status": point["prediction_drift_status"]}
            for point in series
        ],
        "performance": [
            {"batch": evaluation["batch_number"], "value": evaluation["value"], "baseline": evaluation["baseline"],
             "status": evaluation["status"], "labelled_events": evaluation["labelled_events"],
             "model_version": evaluation["model_version"]}
            for evaluation in database.performance_series(limit) if evaluation["batch_number"] is not None
        ],
        "label_coverage": [
            {"batch": batch_number, "events": counts["events"], "labelled": counts["labelled"],
             "accuracy": counts["correct"] / counts["labelled"] if counts["labelled"] else None}
            for batch_number, counts in sorted(coverage.items())
        ],
        "model_performance": [
            {"version": record["version"], "label": f"v{record['version']}", "source": record["source"],
             "stage": record["stage"], "deployment_status": record["deployment_status"],
             "metrics": record["metrics"], "user_provided_metrics": record["user_provided_metrics"],
             "measured_on": "reference data" if record["source"] != "retrained" else "retraining holdout"}
            for record in platform.catalog.list_model_versions(project["id"])
        ],
        "primary_metric": project["primary_metric"],
    }


def feature_charts(platform: "SentinelPlatform", project: Dict[str, Any], limit: int) -> Dict[str, Any]:
    series = platform.databases.get(project["id"]).batch_series(limit)
    names = [feature["name"] for feature in project["feature_schema"]]
    feature_series = {name: {"psi": [], "p_value": []} for name in names}
    for point in series:
        for name in names:
            scores = point["features"].get(name)
            feature_series[name]["psi"].append(scores["psi"] if scores else None)
            feature_series[name]["p_value"].append(scores["p_value"] if scores else None)
    settings = project["settings"]
    return {
        "batches": [point["batch_number"] for point in series],
        "features": [{"name": feature["name"], "type": feature["type"]} for feature in project["feature_schema"]],
        "series": feature_series,
        "thresholds": {"psi": settings["psi_threshold"],
                       "psi_warning": min(settings["psi_warning_threshold"], settings["psi_threshold"])},
    }


def feature_importance(platform: "SentinelPlatform", project: Dict[str, Any], version: Optional[int]) -> Dict[str, Any]:
    version = version or project["deployed_version"] or project["baseline_version"]
    record = platform.catalog.get_model_version(project["id"], version) if version else None
    types = _feature_types(project)
    rows = [
        {**row, "type": types.get(row["feature"], "numerical"),
         "dropped": row.get("importance_mean", 0.0) < IMPORTANCE_DROP_THRESHOLD}
        for row in (record["importance"] if record else [])
    ]
    dropped = sum(1 for row in rows if row["dropped"])
    return {"model_version": version, "total_features": len(rows), "important_features": len(rows) - dropped,
            "dropped_features": dropped, "features": rows,
            "available_versions": [item["version"] for item in platform.catalog.list_model_versions(project["id"]) if item["importance"]]}


def batch_list(platform: "SentinelPlatform", project: Dict[str, Any], limit: int, offset: int) -> Dict[str, Any]:
    database = platform.databases.get(project["id"])
    items = database.list_batches(limit, offset)
    coverage = database.label_coverage_by_batch([item["batch_number"] for item in items])
    for item in items:
        item["labelled"] = coverage.get(item["batch_number"], {}).get("labelled", 0)
    return {"total": database.batch_counts()["total"], "items": items}


def batch_detail(platform: "SentinelPlatform", project: Dict[str, Any], batch_number: int) -> Dict[str, Any]:
    database = platform.databases.get(project["id"])
    batch = database.get_batch(batch_number)
    if batch is None:
        raise NotFoundError(f"Batch {batch_number} not found")
    payload = batch.pop("payload")
    types = _feature_types(project)
    features = [{"feature": name, **scores, "type": types.get(name, scores.get("type"))} for name, scores in payload["features"].items()]
    features.sort(key=lambda feature: feature["psi"], reverse=True)
    labelled_rows = [row for row in database.batch_labels(batch_number) if row["label"] is not None]
    batch_metrics = (
        classification_metrics([row["label"] for row in labelled_rows], [row["prediction"] for row in labelled_rows],
                               project.get("positive_label"))
        if labelled_rows else None
    )
    return {
        **batch,
        "thresholds": payload["thresholds"],
        "data_drift": payload["data_drift"],
        "features": features,
        "distributions": payload["distributions"],
        "prediction_drift": payload["prediction_drift"],
        "performance": {
            **payload["performance"],
            "evaluated_at": database.batch_performance_evaluated_at(batch_number, batch["model_version"]),
        },
        "labels": {"labelled": len(labelled_rows), "events": batch["n_events"], "metrics": batch_metrics},
    }


def models_view(platform: "SentinelPlatform", project: Dict[str, Any]) -> Dict[str, Any]:
    model_name = project["mlflow_model_name"]
    versions = []
    for record in reversed(platform.catalog.list_model_versions(project["id"])):
        baseline = platform.catalog.get_baseline(project["id"], record["version"])
        versions.append({
            **record,
            "mlflow_url": platform.registry.version_url(model_name, record["version"]) if model_name and record["mlflow_run_id"] else None,
            "baseline": {key: baseline[key] for key in ("row_count", "predictions_source", "metrics")} if baseline else None,
            "is_deployed": record["version"] == project["deployed_version"],
            "is_baseline": record["version"] == project["baseline_version"],
        })
    return {
        "mlflow": {"model_name": model_name, "model_url": platform.registry.model_url(model_name)} if model_name else None,
        "production_alias": (platform.registry.production_version(model_name)
                             if model_name and platform.maintenance.registry_ready else None),
        "deployed_version": project["deployed_version"],
        "versions": versions,
        "retraining_requests": platform.catalog.list_retraining_requests(project["id"], 20),
        "retraining_enabled": bool(project["settings"].get("retraining_enabled")),
        "sandbox": platform.sandbox_status(),
    }


def ingestion_view(platform: "SentinelPlatform", project: Dict[str, Any]) -> Dict[str, Any]:
    database = platform.databases.get(project["id"])
    return {
        "events": database.event_counts(),
        "producer_counts": database.producer_counts(),
        "storage": storage_usage(database, platform.settings.retention.project_storage_cap_bytes),
        "rejection_reasons": database.rejection_reasons(),
        "recent_rejections": database.recent_rejections(20),
        "api_key_prefix": project["api_key_prefix"],
        "endpoint": f"/api/projects/{project['id']}/events",
        "max_events_per_request": platform.settings.capacity.max_events_per_request,
        "retention_days": platform.settings.retention.event_days,
        "scheduler": platform.scheduler.project_state(project["id"]),
        "known_model_versions": platform.catalog.baseline_versions(project["id"]),
    }


def labels_view(platform: "SentinelPlatform", project: Dict[str, Any]) -> Dict[str, Any]:
    summary = platform.databases.get(project["id"]).label_summary()
    summary["coverage"] = summary["labelled"] / summary["events"] if summary["events"] else None
    summary["label_values"] = project["label_values"]
    return summary


def activity_view(platform: "SentinelPlatform", project: Dict[str, Any], limit: int, kind: Optional[str]) -> List[Dict[str, Any]]:
    return platform.databases.get(project["id"]).list_activity(limit, kind)


def critical_alerts_view(platform: "SentinelPlatform", limit: int, offset: int) -> Dict[str, Any]:
    alerts: List[Dict[str, Any]] = []
    total, unread = 0, 0
    for project in platform.catalog.list_projects():
        database = platform.databases.get(project["id"])
        counts = database.critical_alert_counts()
        total += counts["total"]
        unread += counts["unread"]
        alerts.extend({**alert, "project_id": project["id"], "project_name": project["name"]}
                      for alert in database.critical_alerts(limit + offset))
    alerts.sort(key=lambda alert: (alert["created_at"], alert["project_id"], alert["id"]), reverse=True)
    return {"items": alerts[offset:offset + limit], "total": total, "unread": unread}
