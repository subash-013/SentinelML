"""Model lifecycle after training (flow 5.7, rule R8): manual approval, deployment confirmation, rollback.

"Approved" only moves the MLflow `production` alias. A version counts as deployed when the model
service reports that it is serving it; only then does monitoring switch to that version's baseline.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, Optional

from sentinelml.database import utc_now
from sentinelml.errors import ConflictError, NotFoundError

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

log = logging.getLogger("sentinelml.lifecycle")


class ModelLifecycle:
    def __init__(self, platform: "SentinelPlatform"):
        self.platform = platform

    def _version(self, project: Dict[str, Any], version: int) -> Dict[str, Any]:
        record = self.platform.catalog.get_model_version(project["id"], version)
        if record is None:
            raise NotFoundError(f"Project '{project['name']}' has no model version {version}")
        return record

    def _require_mlflow_model(self, project: Dict[str, Any]) -> None:
        if not project["has_model"]:
            raise ConflictError("This monitoring-only project has no model in MLflow to promote or roll back")

    def approve(self, project: Dict[str, Any], version: int, username: str) -> Dict[str, Any]:
        self._require_mlflow_model(project)
        record = self._version(project, version)
        if record["approval_status"] != "pending":
            raise ConflictError(f"Version {version} is not waiting for approval (approval status: {record['approval_status']})")
        self.platform.registry.set_production_alias(project["mlflow_model_name"], version)
        catalog = self.platform.catalog
        catalog.update_model_version(project["id"], version, approval_status="approved", deployment_status="awaiting",
                                     decided_at=utc_now(), decided_by=username)
        self.platform.notifier.alert(
            self.platform.databases.get(project["id"]), project, "approval", "info",
            f"v{version} approved by {username}; waiting for the model service to deploy it",
            {"alias": f"{project['mlflow_model_name']}@production -> v{version}"},
        )
        return catalog.get_model_version(project["id"], version)

    def decline(self, project: Dict[str, Any], version: int, username: str) -> Dict[str, Any]:
        record = self._version(project, version)
        if record["approval_status"] != "pending":
            raise ConflictError(f"Version {version} is not waiting for approval (approval status: {record['approval_status']})")
        catalog = self.platform.catalog
        catalog.update_model_version(project["id"], version, approval_status="declined", stage="rejected",
                                     decided_at=utc_now(), decided_by=username)
        self.platform.notifier.alert(self.platform.databases.get(project["id"]), project, "approval", "info",
                                     f"v{version} declined by {username}; v{project['deployed_version']} stays in production")
        return catalog.get_model_version(project["id"], version)

    def rollback(self, project: Dict[str, Any], version: int, username: str) -> Dict[str, Any]:
        self._require_mlflow_model(project)
        record = self._version(project, version)
        if record["deployed_at"] is None:
            raise ConflictError(f"Version {version} was never deployed, so it cannot be a rollback target")
        if version == project["deployed_version"]:
            raise ConflictError(f"Version {version} is already deployed")
        self.platform.registry.set_production_alias(project["mlflow_model_name"], version)
        catalog = self.platform.catalog
        catalog.update_model_version(project["id"], version, deployment_status="awaiting",
                                     decided_at=utc_now(), decided_by=username)
        self.platform.notifier.alert(
            self.platform.databases.get(project["id"]), project, "deployment", "warning",
            f"Rollback to v{version} requested by {username}; waiting for the model service to reload",
            {"replacing": f"v{project['deployed_version']}"},
        )
        return catalog.get_model_version(project["id"], version)

    def report_deployment(self, project: Dict[str, Any], version: int, succeeded: bool, detail: Optional[str]) -> Dict[str, Any]:
        """Called by the model service after it loaded (or failed to load) a version."""
        record = self._version(project, version)
        catalog = self.platform.catalog
        database = self.platform.databases.get(project["id"])
        if not succeeded:
            catalog.update_model_version(project["id"], version, deployment_status="failed",
                                         deployment_detail=(detail or "no detail")[:1000])
            self.platform.notifier.alert(database, project, "deployment", "critical",
                                         f"Model service failed to deploy v{version}", {"detail": detail})
            return catalog.get_model_version(project["id"], version)

        previous_version = project["deployed_version"]
        if previous_version == version and record["deployment_status"] == "deployed":
            return record
        if catalog.get_baseline(project["id"], version) is None:
            raise ConflictError(f"Version {version} has no baseline, so monitoring cannot switch to it")
        is_rollback = record["deployed_at"] is not None
        if previous_version is not None and previous_version != version:
            catalog.update_model_version(project["id"], previous_version, stage="archived",
                                         deployment_status="rolled_back" if is_rollback else "replaced")
        catalog.update_model_version(project["id"], version, stage="production", deployment_status="deployed",
                                     deployment_detail=detail, deployed_at=utc_now())
        catalog.update_project(project["id"], deployed_version=version, baseline_version=version)
        self.platform.baselines.invalidate(project["id"])
        title = (f"Rolled back to v{version}" if is_rollback else f"v{version} deployed") + " (confirmed by the model service)"
        self.platform.notifier.alert(database, project, "deployment", "info", title,
                                     {"previous_version": previous_version, "detail": detail})
        log.info("Project %s now serves v%s (previously v%s)", project["id"], version, previous_version)
        return catalog.get_model_version(project["id"], version)
