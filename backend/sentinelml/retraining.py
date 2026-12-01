"""Retraining orchestrator (flow 5.6, rule R7).

critical data drift or critical performance
  -> enabled? cooldown passed? -> enough labelled recent events? (else "waiting_for_labels")
  -> training job in the sandbox -> candidate and current model scored on the same holdout
  -> candidate registered in MLflow -> "pending approval" when it beats the current model, else "rejected".
"""
from __future__ import annotations

import logging
import shutil
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Dict, Optional

import pandas as pd
from sklearn.model_selection import train_test_split

from sentinelml.baselines import PREDICTION_COLUMN, SOURCE_COLUMN, label_strings, read_csv_file, write_baseline_file
from sentinelml.errors import SentinelError
from sentinelml.model_registry import registered_model_name
from sentinelml.schema import coerce_frame

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

log = logging.getLogger("sentinelml.retraining")
IMPORTANCE_SETTINGS = {"repeats": 5, "sample_size": 2000}
RANDOM_SEED = 42


def sandbox_job_spec(project: Dict[str, Any], kind: str, **extra: Any) -> Dict[str, Any]:
    return {
        "kind": kind,
        "target_column": project["target_column"],
        "label_values": project["label_values"],
        "positive_label": project.get("positive_label"),
        "primary_metric": project["primary_metric"],
        "feature_schema": project["feature_schema"],
        "importance": IMPORTANCE_SETTINGS,
        "seed": RANDOM_SEED,
        **extra,
    }


def retraining_blocker(platform: "SentinelPlatform", project: Dict[str, Any]) -> Optional[str]:
    """Why retraining cannot run for this project, or None when it can."""
    if not project["settings"].get("retraining_enabled"):
        return "retraining disabled"
    if not project["has_model"] or not project["has_training_script"]:
        return "no model or training script uploaded"
    if not platform.settings.mlflow_enabled:
        return "MLflow integration disabled"
    if not platform.sandbox_available():
        return "sandbox unavailable"
    return None


class RetrainingOrchestrator:
    def __init__(self, platform: "SentinelPlatform"):
        self.platform = platform
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sentinelml-sandbox")

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=True)

    # ----- decisions -----
    def consider(
        self, project: Dict[str, Any], batch_number: int, model_version: int, data_status: str,
        performance_status: str, data_streak_start: int, performance_streak_start: int,
    ) -> str:
        """Decide what a batch triggers. Returns the action label stored with the batch."""
        catalog = self.platform.catalog
        open_request = catalog.open_retraining_request(project["id"])
        if open_request is not None:
            if open_request["status"] in ("requested", "waiting_for_labels"):
                self.recheck_waiting(project)
                open_request = catalog.get_retraining_request(open_request["id"])
            return f"Retraining {open_request['status'].replace('_', ' ')} (request {open_request['id']})"

        if data_status != "critical" and performance_status != "critical":
            return "Alert generated" if "warning" in (data_status, performance_status) else "None"
        if model_version != project["deployed_version"]:
            return "Alert generated (batch from a model version that is no longer deployed)"
        blocker = retraining_blocker(self.platform, project)
        if blocker:
            return f"Alert generated ({blocker})"
        undecided = next((record for record in catalog.list_model_versions(project["id"])
                          if record["approval_status"] == "pending" or record["deployment_status"] == "awaiting"), None)
        if undecided is not None:
            return f"Alert generated (v{undecided['version']} is awaiting approval or deployment)"
        latest = catalog.latest_retraining_request(project["id"])
        cooldown = int(project["settings"]["cooldown_batches"])
        if latest is not None and batch_number - latest["trigger_batch"] < cooldown:
            return f"Alert generated (retraining cooldown: {cooldown} batches)"

        trigger = "data_drift" if data_status == "critical" else "performance"
        data_since_batch = data_streak_start if trigger == "data_drift" else performance_streak_start
        request_id = catalog.insert_retraining_request({
            "project_id": project["id"], "trigger": trigger, "trigger_batch": batch_number,
            "data_since_batch": data_since_batch, "model_version": model_version, "status": "requested",
        })
        database = self.platform.databases.get(project["id"])
        self.platform.notifier.alert(
            database, project, "retraining", "warning",
            f"Retraining requested (request {request_id}) after critical {trigger.replace('_', ' ')}",
            {"trigger_batch": batch_number, "data_since_batch": data_since_batch, "model_version": model_version},
            batch_number,
        )
        self.recheck_waiting(project)
        request = catalog.get_retraining_request(request_id)
        return f"Retraining {request['status'].replace('_', ' ')} (request {request_id})"

    def recheck_waiting(self, project: Dict[str, Any]) -> None:
        """Start training for an open request once enough labelled events exist (called after batches and label uploads)."""
        catalog = self.platform.catalog
        request = catalog.open_retraining_request(project["id"])
        if request is None or request["status"] not in ("requested", "waiting_for_labels"):
            return
        project = catalog.get_project(project["id"])
        database = self.platform.databases.get(project["id"])
        blocker = retraining_blocker(self.platform, project)
        if blocker:
            detail = f"Waiting: {blocker}"
            if request["detail"] != detail:
                log.warning("Retraining request %d cannot start: %s", request["id"], blocker)
                catalog.update_retraining_request(request["id"], status="requested", detail=detail)
            return
        if request["model_version"] != project["deployed_version"]:
            catalog.update_retraining_request(request["id"], status="failed",
                                              detail="The deployed model changed before training started")
            return
        minimum = self.platform.settings.retraining.min_labelled_events
        labelled = database.count_labelled_since_batch(request["model_version"], request["data_since_batch"])
        if labelled < minimum:
            if request["status"] != "waiting_for_labels":
                self.platform.notifier.alert(
                    database, project, "retraining", "info", f"Retraining request {request['id']} is waiting for labels",
                    {"labelled_events": labelled, "required": minimum},
                )
            catalog.update_retraining_request(request["id"], status="waiting_for_labels", labelled_events=labelled,
                                              detail=f"{labelled} of {minimum} labelled events since batch {request['data_since_batch']}")
            return
        used = min(labelled, self.platform.settings.retraining.max_recent_events)
        catalog.update_retraining_request(request["id"], status="training", labelled_events=labelled,
                                          detail=f"Training on the latest {used} of {labelled} labelled events")
        self.platform.notifier.alert(database, project, "retraining", "info",
                                     f"Retraining request {request['id']}: training started", {"labelled_events": labelled})
        self.executor.submit(self._train_safely, project["id"], request["id"])

    # ----- training -----
    def _train_safely(self, project_id: int, request_id: int) -> None:
        project = self.platform.catalog.get_project(project_id)
        database = self.platform.databases.get(project_id)
        try:
            self._train(project, request_id)
        except Exception as error:
            log.exception("Retraining request %d of project %d failed", request_id, project_id)
            detail = str(error) if isinstance(error, SentinelError) else f"{type(error).__name__}: {error}"
            self.platform.catalog.update_retraining_request(request_id, status="failed", detail=detail[:2000])
            self.platform.notifier.alert(database, project, "retraining", "critical",
                                         f"Retraining request {request_id} failed", {"error": detail[:500]})

    def _training_frames(self, project: Dict[str, Any], request: Dict[str, Any]) -> Dict[str, pd.DataFrame]:
        settings = self.platform.settings.retraining
        database = self.platform.databases.get(project["id"])
        target = project["target_column"]
        schema = project["feature_schema"]
        recent_rows = database.labelled_events_since_batch(request["model_version"], request["data_since_batch"],
                                                           settings.max_recent_events)
        recent = coerce_frame(pd.DataFrame([row["features"] for row in recent_rows]), schema)
        recent[target] = [row["label"] for row in recent_rows]
        label_counts = recent[target].value_counts()
        stratify = recent[target] if len(label_counts) > 1 and label_counts.min() >= 2 else None
        recent_train, holdout = train_test_split(recent, test_size=settings.holdout_fraction,
                                                 random_state=RANDOM_SEED, stratify=stratify)
        reference = pd.DataFrame()
        baseline = self.platform.catalog.get_baseline(project["id"], request["model_version"])
        if baseline and baseline["has_labels"] and settings.reference_rows > 0:
            reference_file = read_csv_file(baseline["reference_path"], "the current baseline")
            reference = reference_file.drop(columns=[PREDICTION_COLUMN])
            if len(reference) > settings.reference_rows:
                reference = reference.sample(n=settings.reference_rows, random_state=RANDOM_SEED)
            reference[target] = label_strings(reference[target])
            reference[SOURCE_COLUMN] = "reference"
        recent_train = recent_train.assign(**{SOURCE_COLUMN: "recent"})
        return {
            "training_data": pd.concat([reference, recent_train], ignore_index=True),
            "holdout": holdout.reset_index(drop=True),
            "baseline_rows": recent.reset_index(drop=True),
        }

    def _train(self, project: Dict[str, Any], request_id: int) -> None:
        platform = self.platform
        request = platform.catalog.get_retraining_request(request_id)
        database = platform.databases.get(project["id"])
        frames = self._training_frames(project, request)
        project_dir = platform.settings.project_files_dir(project["id"])
        job = platform.sandbox.new_job(project["id"], "train")
        platform.catalog.update_retraining_request(request_id, sandbox_job_id=job.job_id)
        try:
            for name, frame in frames.items():
                frame.to_csv(job.input_dir / f"{name}.csv", index=False)
            shutil.copy2(project_dir / "train.py", job.input_dir / "train.py")
            platform.registry.download_version(project["mlflow_model_name"], request["model_version"],
                                               job.input_dir / "current_model_download")
            current_model_dir = next((job.input_dir / "current_model_download").rglob("MLmodel")).parent
            shutil.move(str(current_model_dir), job.input_dir / "current_model")
            shutil.rmtree(job.input_dir / "current_model_download", ignore_errors=True)
            spec = sandbox_job_spec(
                project, "train", training_file="training_data.csv", holdout_file="holdout.csv",
                baseline_file="baseline_rows.csv", current_model_dir="current_model", script_file="train.py",
                parameters=project["training_parameters"],
            )
            result = platform.sandbox.run(job, project["id"], spec, platform.project_requirements(project["id"]),
                                          platform.settings.sandbox.train_timeout_minutes)
            self._register_candidate(project, request, job, frames, result, database)
        finally:
            platform.sandbox.cleanup(job)

    def _register_candidate(self, project, request, job, frames, result, database) -> None:
        platform = self.platform
        primary_metric = project["primary_metric"]
        candidate_metrics, current_metrics = result["candidate_metrics"], result["current_metrics"]
        improvement = candidate_metrics[primary_metric] - current_metrics[primary_metric]
        min_improvement = float(project["settings"]["min_improvement"])
        eligible = improvement >= min_improvement
        version, run_id = platform.registry.register_version(
            project["mlflow_model_name"] or registered_model_name(project["slug"]),
            f"sentinelml/{project['slug']}", job.output_dir / "candidate_model",
            run_name=f"retrain-request-{request['id']}",
            params={"trigger": request["trigger"], "trigger_batch": request["trigger_batch"],
                    "data_since_batch": request["data_since_batch"], "replaces_version": request["model_version"],
                    "training_rows": len(frames["training_data"]), "holdout_rows": len(frames["holdout"]),
                    **{f"param_{name}": value for name, value in project["training_parameters"].items()}},
            metrics={**{f"holdout_{name}": value for name, value in candidate_metrics.items()},
                     **{f"current_holdout_{name}": value for name, value in current_metrics.items()},
                     "holdout_improvement": improvement},
            tags={"sentinelml.project": project["slug"], "sentinelml.source": "retrained",
                  "sentinelml.eligible": str(eligible).lower()},
        )
        baseline_predictions = read_csv_file(job.output_dir / "baseline_predictions.csv", "baseline predictions")
        baseline_rows = frames["baseline_rows"]
        reference_path = platform.settings.project_files_dir(project["id"]) / "baselines" / f"v{version}.csv"
        row_count = write_baseline_file(
            reference_path, baseline_rows, project["feature_schema"], baseline_predictions[PREDICTION_COLUMN],
            project["target_column"], baseline_rows[project["target_column"]],
        )
        platform.catalog.upsert_baseline({
            "project_id": project["id"], "model_version": version, "reference_path": reference_path,
            "row_count": row_count, "predictions_source": "generated", "has_labels": True, "metrics": candidate_metrics,
        })
        comparison = {
            "primary_metric": primary_metric, "candidate": candidate_metrics, "current": current_metrics,
            "current_version": request["model_version"], "improvement": improvement,
            "min_improvement": min_improvement, "eligible": eligible, "holdout_rows": len(frames["holdout"]),
            "training_rows": len(frames["training_data"]),
        }
        platform.catalog.insert_model_version({
            "project_id": project["id"], "version": version, "source": "retrained",
            "stage": "candidate" if eligible else "rejected",
            "approval_status": "pending" if eligible else "not_eligible",
            "deployment_status": "not_deployed", "mlflow_run_id": run_id, "metrics": candidate_metrics,
            "comparison": comparison, "importance": result.get("importance", []), "retraining_request_id": request["id"],
        })
        status = "candidate_ready" if eligible else "rejected"
        detail = (f"v{version} {primary_metric} {candidate_metrics[primary_metric]:.4f} vs current "
                  f"{current_metrics[primary_metric]:.4f} on {len(frames['holdout'])} holdout rows "
                  f"(improvement {improvement:+.4f}, required {min_improvement:+.4f})")
        platform.catalog.update_retraining_request(request["id"], status=status, candidate_version=version, detail=detail)
        title = (f"Candidate v{version} is ready for approval" if eligible
                 else f"Candidate v{version} rejected: not better than v{request['model_version']}")
        platform.notifier.alert(database, project, "retraining", "warning" if eligible else "info", title,
                                {"detail": detail, "mlflow": platform.registry.version_url(project["mlflow_model_name"], version)})
