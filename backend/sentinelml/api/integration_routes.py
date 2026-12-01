"""Machine-facing endpoints used by the model service: events, labels and deployment reports.

All accept the project API key in the X-API-Key header; label uploads also accept a dashboard session.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel, Field

from sentinelml.api.dependencies import get_platform, project_for_api_key, project_for_user_or_api_key, session_user
from sentinelml.errors import ConflictError, RequestValidationError
from sentinelml.labels import parse_label_csv, parse_label_json, split_by_label_validity
from sentinelml.monitoring_job import SEVERITY_TO_STATUS
from sentinelml.platform import SentinelPlatform
from sentinelml.retraining import retraining_blocker
from sentinelml.schema import frame_from_feature_rows, validate_event_features

router = APIRouter(prefix="/projects/{project_id}")
MAX_LABEL_FILE_BYTES = 50 * 1024 * 1024


class DeploymentReport(BaseModel):
    model_version: int = Field(ge=1)
    status: str = Field(pattern="^(deployed|failed)$")
    detail: Optional[str] = Field(default=None, max_length=1000)


class DriftPreview(BaseModel):
    features: list[Dict[str, Any]] = Field(min_length=1, max_length=10000)


@router.get("/monitoring-status")
def monitoring_status(
    project: Dict[str, Any] = Depends(project_for_api_key),
    platform: SentinelPlatform = Depends(get_platform),
):
    """Bounded, project-key scoped feedback for external traffic producers."""
    database = platform.databases.get(project["id"])
    latest = database.latest_batch()
    request = platform.catalog.latest_retraining_request(project["id"])
    candidate_pending = any(
        record["approval_status"] == "pending" or record["deployment_status"] == "awaiting"
        for record in platform.catalog.list_model_versions(project["id"])
    )
    cooldown = int(project["settings"]["cooldown_batches"])
    return {
        "project_id": project["id"], "status": project["status"],
        "deployed_version": project["deployed_version"], "baseline_version": project["baseline_version"],
        "batch_size": project["settings"]["batch_size"],
        "events": database.event_counts(), "latest_batch": latest,
        "monitoring": platform.scheduler.project_state(project["id"]),
        "retraining_blocker": retraining_blocker(platform, project),
        "candidate_pending": candidate_pending,
        "cooldown_remaining_batches": max(0, cooldown - ((latest["batch_number"] if latest else 0)
                                                        - request["trigger_batch"])) if request else 0,
        "min_labelled_events": platform.settings.retraining.min_labelled_events,
        "retraining_request": {key: request[key] for key in (
            "id", "status", "trigger_batch", "data_since_batch", "model_version", "candidate_version",
        )} if request else None,
    }


@router.post("/drift-preview")
def drift_preview(
    body: DriftPreview, project: Dict[str, Any] = Depends(project_for_api_key),
    platform: SentinelPlatform = Depends(get_platform),
):
    """Evaluate an input sample against the current baseline without storing events or alerts."""
    if project["status"] != "active" or project["baseline_version"] is None:
        raise ConflictError("An active project with a baseline is required")
    rows = []
    for features in body.features:
        clean, reason = validate_event_features(features, project["feature_schema"])
        if clean is None:
            raise RequestValidationError(reason or "Invalid feature row")
        rows.append(clean)
    baseline = platform.baselines.get(project, project["baseline_version"])
    detection = baseline.detector.detect_drift(frame_from_feature_rows(rows, project["feature_schema"]))
    return {
        "model_version": project["baseline_version"],
        "data_drift_status": SEVERITY_TO_STATUS[detection["severity"]],
        "n_drifted": detection["n_drifted"], "n_features": detection["n_features"],
        "global_psi": detection["overall_psi"],
    }


@router.post("/events")
def ingest_events(
    body: Any = Body(...), project: Dict[str, Any] = Depends(project_for_api_key),
    platform: SentinelPlatform = Depends(get_platform),
):
    """Accepts one event object, or {"events": [...]}."""
    raw_events = body.get("events") if isinstance(body, dict) and "events" in body else [body]
    if not isinstance(raw_events, list):
        raise RequestValidationError("'events' must be a list")
    return platform.ingestion.ingest(project, platform.databases.get(project["id"]), raw_events)


@router.post("/labels")
async def upload_labels(
    request: Request, project: Dict[str, Any] = Depends(project_for_user_or_api_key),
    platform: SentinelPlatform = Depends(get_platform),
):
    """CSV upload (multipart field 'file', optional 'replace') or JSON {"labels": [...], "replace": false}."""
    if project["status"] not in ("active", "paused"):
        raise ConflictError(f"Project '{project['name']}' is {project['status']} and does not accept labels")
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise RequestValidationError("Attach the label CSV in the 'file' field")
        content = await upload.read(MAX_LABEL_FILE_BYTES + 1)
        if len(content) > MAX_LABEL_FILE_BYTES:
            raise RequestValidationError("The label file is larger than 50 MB")
        rows, replace, file_name = parse_label_csv(content), str(form.get("replace", "false")).lower() == "true", upload.filename
    else:
        try:
            body = await request.json()
        except ValueError as error:
            raise RequestValidationError(f"Send a CSV file or a JSON body: {error}") from error
        if not isinstance(body, dict):
            raise RequestValidationError('Send a JSON object like {"labels": [{"event_id": "...", "label": "..."}]}')
        rows, replace, file_name = parse_label_json(body.get("labels")), bool(body.get("replace", False)), None
    valid_rows, invalid_rows = split_by_label_validity(rows, project["label_values"])
    source = "dashboard" if session_user(request) else "api"
    database = platform.databases.get(project["id"])
    report = database.apply_labels(valid_rows, replace, source, file_name, invalid_rows)
    if report["matched"] or report["replaced"]:
        platform.retraining.recheck_waiting(project)
    if source == "dashboard" or report["conflicting"] or report["invalid_label"] or report["unknown_event"]:
        severity = "warning" if (report["conflicting"] or report["invalid_label"] or report["unknown_event"]) else "info"
        database.add_activity("labels", severity, f"Label upload: {report['matched']} matched, {report['replaced']} replaced",
                              {key: report[key] for key in ("total_rows", "unknown_event", "duplicate", "conflicting", "invalid_label")})
    return report


@router.post("/deployments")
def report_deployment(
    report: DeploymentReport, project: Dict[str, Any] = Depends(project_for_api_key),
    platform: SentinelPlatform = Depends(get_platform),
):
    record = platform.lifecycle.report_deployment(project, report.model_version, report.status == "deployed", report.detail)
    return {"model_version": record["version"], "deployment_status": record["deployment_status"]}
