"""Health, dashboard sign-in and instance status."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel

from sentinelml.api.dependencies import get_platform, require_user, session_user
from sentinelml.dashboard_views import critical_alerts_view
from sentinelml.auth import SESSION_COOKIE_NAME, credentials_match
from sentinelml.errors import AuthenticationError
from sentinelml.metrics import SUPPORTED_METRICS
from sentinelml.platform import SentinelPlatform
from sentinelml.settings import PROJECT_SETTING_LIMITS

router = APIRouter()


class LoginRequest(BaseModel):
    username: str
    password: str


@router.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@router.post("/auth/login")
def login(body: LoginRequest, request: Request, response: Response, platform: SentinelPlatform = Depends(get_platform)):
    client = request.client.host if request.client else "unknown"
    login_throttle = request.app.state.login_throttle
    if login_throttle.is_blocked(client):
        raise AuthenticationError("Too many failed sign-in attempts; wait five minutes and try again")
    security = platform.settings.security
    if not credentials_match(body.username, body.password, security.admin_username, security.admin_password):
        login_throttle.record_failure(client)
        raise AuthenticationError("Wrong username or password")
    login_throttle.reset(client)
    response.set_cookie(
        SESSION_COOKIE_NAME, platform.sessions.create(body.username), max_age=platform.sessions.lifetime_seconds,
        httponly=True, samesite="strict", secure=request.url.scheme == "https", path="/",
    )
    return {"username": body.username}


@router.post("/auth/logout")
def logout(response: Response) -> Dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"signed_out": True}


@router.get("/auth/me")
def current_user(request: Request) -> Dict[str, Any]:
    return {"username": session_user(request)}


@router.get("/system")
def system_status(platform: SentinelPlatform = Depends(get_platform), username: str = Depends(require_user)) -> Dict[str, Any]:
    settings = platform.settings
    maintenance = platform.maintenance
    return {
        "username": username,
        "capacity": {
            "max_projects": settings.capacity.max_projects,
            "counted_projects": platform.catalog.count_counted_projects(),
            "monitoring_workers": settings.capacity.monitoring_workers,
        },
        "scheduler": platform.scheduler.status(),
        "sandbox": platform.sandbox_status(),
        "mlflow": {"enabled": settings.mlflow_enabled, "ready": maintenance.registry_ready,
                   "error": maintenance.registry_error,
                   "ui_url": settings.network.mlflow_public_url if settings.mlflow_enabled else ""},
        "disk": maintenance.disk_status,
        "limits": {name: {"min": low, "max": high, "step": step} for name, (low, high, step) in PROJECT_SETTING_LIMITS.items()},
        "defaults": settings.default_project_settings(),
        "supported_metrics": list(SUPPORTED_METRICS),
        "retention": {"event_days": settings.retention.event_days, "result_days": settings.retention.result_days,
                      "project_storage_cap_mb": settings.retention.project_storage_cap_mb},
        "retraining": {"min_labelled_events": settings.retraining.min_labelled_events,
                       "holdout_fraction": settings.retraining.holdout_fraction},
    }


@router.get("/alerts")
def critical_alerts(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                    platform: SentinelPlatform = Depends(get_platform), username: str = Depends(require_user)):
    return critical_alerts_view(platform, limit, offset)


@router.post("/alerts/viewed")
def view_all_alerts(platform: SentinelPlatform = Depends(get_platform), username: str = Depends(require_user)):
    databases = [platform.databases.get(project["id"]) for project in platform.catalog.list_projects()]
    cutoffs = [(database, database.latest_critical_alert_id()) for database in databases]
    for database, cutoff in cutoffs:
        database.view_all_critical_alerts(cutoff)
    return {"viewed": True}


@router.post("/alerts/{project_id}/{activity_id}/viewed")
def view_alert(project_id: int, activity_id: int, platform: SentinelPlatform = Depends(get_platform),
               username: str = Depends(require_user)):
    platform.project(project_id)
    platform.databases.get(project_id).view_critical_alert(activity_id)
    return {"viewed": True}
