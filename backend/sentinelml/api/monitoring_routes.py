"""Read-only dashboard data for one project: summary, charts, importance, batches and history."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from sentinelml import dashboard_views
from sentinelml.api.dependencies import get_platform, project_for_user
from sentinelml.platform import SentinelPlatform

router = APIRouter(prefix="/projects/{project_id}")


@router.get("/summary")
def summary(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.project_summary(platform, project)


@router.get("/charts/global")
def global_charts(limit: int = Query(300, ge=1, le=2000), project: Dict[str, Any] = Depends(project_for_user),
                  platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.global_charts(platform, project, limit)


@router.get("/traffic")
def traffic(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.traffic_view(platform, project)


@router.get("/charts/features")
def feature_charts(limit: int = Query(300, ge=1, le=2000), project: Dict[str, Any] = Depends(project_for_user),
                   platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.feature_charts(platform, project, limit)


@router.get("/feature-importance")
def feature_importance(version: Optional[int] = Query(None, ge=1), project: Dict[str, Any] = Depends(project_for_user),
                       platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.feature_importance(platform, project, version)


@router.get("/batches")
def batches(limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
            project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.batch_list(platform, project, limit, offset)


@router.get("/batches/{batch_number}")
def batch(batch_number: int, project: Dict[str, Any] = Depends(project_for_user),
          platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.batch_detail(platform, project, batch_number)


@router.get("/activity")
def activity(limit: int = Query(100, ge=1, le=1000), kind: Optional[str] = Query(None),
             project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.activity_view(platform, project, limit, kind)


@router.get("/ingestion")
def ingestion(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.ingestion_view(platform, project)


@router.get("/labels")
def labels(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.labels_view(platform, project)


@router.get("/models")
def models(project: Dict[str, Any] = Depends(project_for_user), platform: SentinelPlatform = Depends(get_platform)):
    return dashboard_views.models_view(platform, project)
