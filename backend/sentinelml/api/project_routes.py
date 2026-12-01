"""Projects: list, create (multipart upload), inspect, change settings and state, rotate the API key, delete."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel, ConfigDict, StrictStr

from sentinelml.api.dependencies import get_platform, project_for_user, require_user
from sentinelml.dashboard_views import project_overview, project_summary
from sentinelml.errors import RequestValidationError
from sentinelml.platform import SentinelPlatform
from sentinelml.projects import ProjectSubmission

router = APIRouter()
UPLOAD_CHUNK_BYTES = 1024 * 1024


class ProjectDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr
    description: StrictStr


def _parse_json_field(raw: Optional[str], field_name: str) -> Dict[str, Any]:
    if raw is None or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except ValueError as error:
        raise RequestValidationError(f"{field_name} must be a JSON object: {error}") from error
    if not isinstance(value, dict):
        raise RequestValidationError(f"{field_name} must be a JSON object")
    return value


def _save_upload(upload: Optional[UploadFile], destination: Path, max_bytes: int) -> Optional[Path]:
    if upload is None or not upload.filename:
        return None
    written = 0
    with open(destination, "wb") as sink:
        while chunk := upload.file.read(UPLOAD_CHUNK_BYTES):
            written += len(chunk)
            if written > max_bytes:
                raise RequestValidationError(f"{upload.filename} is larger than {max_bytes // (1024 * 1024)} MB")
            sink.write(chunk)
    if written == 0:
        raise RequestValidationError(f"{upload.filename} is empty")
    return destination


@router.get("/projects")
def list_projects(platform: SentinelPlatform = Depends(get_platform), username: str = Depends(require_user)):
    return [project_summary(platform, project) for project in platform.catalog.list_projects()]


@router.post("/projects", status_code=201)
def create_project(
    name: str = Form(...),
    target_column: str = Form(...),
    primary_metric: str = Form("accuracy"),
    description: str = Form(""),
    positive_label: Optional[str] = Form(None),
    type_overrides: Optional[str] = Form(None),
    settings: Optional[str] = Form(None),
    training_parameters: Optional[str] = Form(None),
    user_provided_metrics: Optional[str] = Form(None),
    reference_data: UploadFile = File(...),
    model: Optional[UploadFile] = File(None),
    reference_predictions: Optional[UploadFile] = File(None),
    training_script: Optional[UploadFile] = File(None),
    requirements: Optional[UploadFile] = File(None),
    platform: SentinelPlatform = Depends(get_platform),
    username: str = Depends(require_user),
):
    max_bytes = platform.settings.capacity.max_upload_mb * 1024 * 1024
    staging_dir = platform.settings.uploads_dir / "staging" / uuid.uuid4().hex
    staging_dir.mkdir(parents=True)
    try:
        submission = ProjectSubmission(
            name=name, target_column=target_column.strip(), primary_metric=primary_metric.strip(),
            description=description, positive_label=positive_label.strip() if positive_label and positive_label.strip() else None,
            type_overrides=_parse_json_field(type_overrides, "type_overrides"),
            settings_overrides=_parse_json_field(settings, "settings"),
            training_parameters=_parse_json_field(training_parameters, "training_parameters"),
            user_provided_metrics=_parse_json_field(user_provided_metrics, "user_provided_metrics"),
            reference_path=_save_upload(reference_data, staging_dir / "reference.csv", max_bytes),
            model_zip_path=_save_upload(model, staging_dir / "model.zip", max_bytes),
            predictions_path=_save_upload(reference_predictions, staging_dir / "predictions.csv", max_bytes),
            training_script_path=_save_upload(training_script, staging_dir / "train.py", max_bytes),
            requirements_path=_save_upload(requirements, staging_dir / "requirements.txt", max_bytes),
        )
        if submission.reference_path is None:
            raise RequestValidationError("reference_data is required")
        created = platform.projects.create(submission, staging_dir)
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)
    return {"project": project_overview(platform, created["project"]), "api_key": created["api_key"]}


@router.get("/projects/{project_id}")
def get_project(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return project_overview(platform, project)


@router.get("/projects/{project_id}/slack")
def slack_status(offset: int = Query(0, ge=0), project: Dict[str, Any] = Depends(project_for_user),
                 platform: SentinelPlatform = Depends(get_platform)):
    return platform.notifier.status(project["id"], offset)


@router.put("/projects/{project_id}/slack", status_code=204)
def configure_slack(
    payload: Dict[str, Any] = Body(...), project: Dict[str, Any] = Depends(project_for_user),
    platform: SentinelPlatform = Depends(get_platform),
):
    if set(payload) != {"webhook_url"} or not isinstance(payload["webhook_url"], str):
        raise RequestValidationError("Provide a Slack webhook URL")
    platform.notifier.configure(project["id"], payload["webhook_url"])


@router.delete("/projects/{project_id}/slack", status_code=204)
def disable_slack(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    platform.notifier.disable(project["id"])


@router.post("/projects/{project_id}/slack/test", status_code=204)
def test_slack(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    platform.notifier.test(project)


@router.post("/projects/{project_id}/slack/deliveries/{delivery_id}/retry", status_code=204)
def retry_slack(
    delivery_id: int, project: Dict[str, Any] = Depends(project_for_user),
    platform: SentinelPlatform = Depends(get_platform),
):
    platform.notifier.retry(project["id"], delivery_id)


@router.patch("/projects/{project_id}/settings")
def update_settings(
    changes: Dict[str, Any] = Body(...), project: Dict[str, Any] = Depends(project_for_user),
    platform: SentinelPlatform = Depends(get_platform),
):
    return project_overview(platform, platform.projects.update_settings(project, changes))


@router.patch("/projects/{project_id}")
def update_project_details(
    details: ProjectDetails, project: Dict[str, Any] = Depends(project_for_user),
    platform: SentinelPlatform = Depends(get_platform),
):
    return project_overview(platform, platform.projects.update_details(project, details.name, details.description))


@router.post("/projects/{project_id}/api-key")
def regenerate_api_key(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    regenerated = platform.projects.regenerate_api_key(project)
    return {"project": project_overview(platform, regenerated["project"]), "api_key": regenerated["api_key"]}


@router.post("/projects/{project_id}/pause")
def pause_project(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return project_overview(platform, platform.projects.change_status(project, "pause"))


@router.post("/projects/{project_id}/resume")
def resume_project(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return project_overview(platform, platform.projects.change_status(project, "resume"))


@router.post("/projects/{project_id}/archive")
def archive_project(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return project_overview(platform, platform.projects.change_status(project, "archive"))


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    platform.projects.delete(project)
