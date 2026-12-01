"""Project creation (flow 5.1) and project state changes.

Creation validates everything synchronously, stores the project as "draft", and finishes in the
background: register version 1 in MLflow, generate reference predictions and baseline metrics in the
sandbox (decision D6), then mark the project "active".
"""
from __future__ import annotations

import ast
import logging
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

import pandas as pd

from sentinelml.auth import generate_api_key
from sentinelml.baselines import PREDICTION_COLUMN, RESERVED_COLUMNS, label_strings, read_csv_file, write_baseline_file
from sentinelml.errors import CapacityError, ConflictError, RequestValidationError, SandboxError, SentinelError
from sentinelml.metrics import SUPPORTED_METRICS
from sentinelml.model_registry import registered_model_name
from sentinelml.retraining import sandbox_job_spec
from sentinelml.schema import coerce_frame, infer_feature_schema
from sentinelml.settings import check_project_settings_consistency, validate_project_settings

if TYPE_CHECKING:
    from sentinelml.platform import SentinelPlatform

log = logging.getLogger("sentinelml.projects")
MAX_NAME_LENGTH = 80
MAX_LABEL_VALUES = 100
MAX_REQUIREMENTS_BYTES = 64 * 1024
MAX_PREDICTION_DISAGREEMENT = 0.01
STATUS_TRANSITIONS = {"pause": ("active",), "resume": ("paused",), "archive": ("active", "paused", "failed")}


@dataclass
class ProjectSubmission:
    name: str
    target_column: str
    primary_metric: str
    reference_path: Path
    description: str = ""
    positive_label: Optional[str] = None
    type_overrides: Dict[str, str] = field(default_factory=dict)
    settings_overrides: Dict[str, Any] = field(default_factory=dict)
    training_parameters: Dict[str, Any] = field(default_factory=dict)
    user_provided_metrics: Dict[str, float] = field(default_factory=dict)
    model_zip_path: Optional[Path] = None
    predictions_path: Optional[Path] = None
    training_script_path: Optional[Path] = None
    requirements_path: Optional[Path] = None


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "project"


def extract_model_zip(zip_path: Path, destination: Path, max_bytes: int) -> None:
    """Safely extract a zipped MLflow model folder: no absolute paths, no '..', bounded size, MLmodel required."""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]
            if sum(member.file_size for member in members) > max_bytes:
                raise RequestValidationError(f"The model archive expands to more than {max_bytes // (1024 * 1024)} MB")
            for member in members:
                member_path = Path(member.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise RequestValidationError(f"Unsafe path in model archive: {member.filename}")
            mlmodel_members = [Path(member.filename) for member in members if Path(member.filename).name == "MLmodel"]
            if len(mlmodel_members) != 1:
                raise RequestValidationError("The model archive must contain exactly one MLflow model (one MLmodel file)")
            model_root = mlmodel_members[0].parent
            destination.mkdir(parents=True, exist_ok=True)
            for member in members:
                member_path = Path(member.filename)
                if model_root.parts and member_path.parts[:len(model_root.parts)] != model_root.parts:
                    continue
                target = destination / member_path.relative_to(model_root)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, open(target, "wb") as sink:
                    shutil.copyfileobj(source, sink)
    except zipfile.BadZipFile as error:
        raise RequestValidationError(f"The model file is not a valid zip archive: {error}") from error


def validate_training_script(script_path: Path) -> None:
    """Parse (never execute) the script and require a top-level train(training_data, target_column, parameters)."""
    try:
        tree = ast.parse(script_path.read_text(encoding="utf-8"), filename="train.py")
    except (SyntaxError, UnicodeDecodeError) as error:
        raise RequestValidationError(f"The training script is not valid Python: {error}") from error
    train_function = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "train"), None)
    if train_function is None or len(train_function.args.args) < 3:
        raise RequestValidationError(
            "The training script must define a top-level function train(training_data, target_column, parameters)"
        )


def validate_requirements(requirements_path: Optional[Path]) -> str:
    if requirements_path is None:
        return ""
    raw = requirements_path.read_bytes()
    if len(raw) > MAX_REQUIREMENTS_BYTES:
        raise RequestValidationError("requirements.txt is larger than 64 KB")
    text = raw.decode("utf-8", errors="replace")
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("-"):
            raise RequestValidationError(f"requirements.txt options are not allowed (found '{stripped}'); list packages only")
    return text


class ProjectService:
    def __init__(self, platform: "SentinelPlatform"):
        self.platform = platform

    # ----- creation -----
    def create(self, submission: ProjectSubmission, staging_dir: Path) -> Dict[str, Any]:
        """Validate a submission and store the project as a draft. Returns the project and its one-time API key."""
        platform = self.platform
        catalog = platform.catalog
        if catalog.count_counted_projects() >= platform.settings.capacity.max_projects:
            raise CapacityError(
                f"This instance already has the maximum of {platform.settings.capacity.max_projects} projects; "
                "archive or delete one first"
            )
        name = submission.name.strip()
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise RequestValidationError(f"Project name must be 1 to {MAX_NAME_LENGTH} characters")
        if catalog.find_project_by_name(name):
            raise ConflictError(f"A project named '{name}' already exists")

        reference, labels, label_values = self._validated_reference(submission)
        schema, problems = infer_feature_schema(reference, [submission.target_column], submission.type_overrides)
        if problems:
            raise RequestValidationError("; ".join(problems))
        self._validate_metric_choice(submission, label_values)
        project_settings = self._merged_settings(submission)
        has_model = submission.model_zip_path is not None
        has_script = submission.training_script_path is not None
        if has_model and not platform.settings.mlflow_enabled:
            raise RequestValidationError(
                "Uploading a model requires the external MLflow integration; enable SENTINEL_MLFLOW_ENABLED"
            )
        if has_script and not has_model:
            raise RequestValidationError("A training script needs the current model as well (upload the model)")
        if project_settings["retraining_enabled"] and not has_script:
            raise RequestValidationError("Retraining needs a training script")
        if has_script:
            validate_training_script(submission.training_script_path)
        requirements = validate_requirements(submission.requirements_path)
        if has_model:
            extract_model_zip(submission.model_zip_path, staging_dir / "model", platform.settings.capacity.max_upload_mb * 1024 * 1024)
        uploaded_predictions = self._validated_predictions(submission.predictions_path, len(reference), label_values)
        if uploaded_predictions is None and not (has_model and platform.sandbox_available()):
            raise RequestValidationError(
                "Upload reference predictions: they cannot be generated without a model and an available sandbox"
            )

        sample_positions = self._reference_sample(len(reference))
        reference, labels = reference.iloc[sample_positions], labels.iloc[sample_positions]
        if uploaded_predictions is not None:
            uploaded_predictions = uploaded_predictions.iloc[sample_positions]

        plain_key, key_hash, key_prefix = generate_api_key()
        slug = self._unique_slug(name)
        project_id = catalog.insert_project({
            "name": name, "slug": slug, "description": submission.description.strip(), "status": "draft",
            "status_reason": "Validating the model and generating the reference baseline",
            "target_column": submission.target_column, "label_values": label_values,
            "positive_label": submission.positive_label, "primary_metric": submission.primary_metric,
            "feature_schema": schema, "settings": project_settings, "training_parameters": submission.training_parameters,
            "has_model": has_model, "has_training_script": has_script,
            "mlflow_model_name": registered_model_name(slug) if has_model else None,
            "api_key_hash": key_hash, "api_key_prefix": key_prefix,
        })
        project_dir = platform.settings.project_files_dir(project_id)
        self._store_files(project_dir, staging_dir, reference, labels, submission, uploaded_predictions, requirements)
        platform.databases.get(project_id)
        project = catalog.get_project(project_id)
        platform.databases.get(project_id).add_activity("project", "info", f"Project '{name}' created; preparing baseline")
        platform.retraining.executor.submit(self._finalize_safely, project_id, submission.user_provided_metrics)
        return {"project": project, "api_key": plain_key}

    def _validated_reference(self, submission: ProjectSubmission):
        settings = self.platform.settings.monitoring
        reference = read_csv_file(submission.reference_path, "the reference data")
        reserved = [column for column in RESERVED_COLUMNS if column in reference.columns]
        if reserved:
            raise RequestValidationError(f"Reference data must not contain reserved column(s): {', '.join(reserved)}")
        if submission.target_column not in reference.columns:
            raise RequestValidationError(f"Reference data has no label column '{submission.target_column}'")
        if len(reference) < settings.min_reference_rows:
            raise RequestValidationError(
                f"Reference data needs at least {settings.min_reference_rows} rows (found {len(reference)})"
            )
        if reference[submission.target_column].isna().any():
            raise RequestValidationError(f"Label column '{submission.target_column}' has missing values")
        labels = label_strings(reference[submission.target_column])
        label_values = sorted(labels.unique().tolist())
        if not 2 <= len(label_values) <= MAX_LABEL_VALUES:
            raise RequestValidationError(f"The label column must have 2 to {MAX_LABEL_VALUES} distinct values (found {len(label_values)})")
        return reference.drop(columns=[submission.target_column]), labels, label_values

    def _validate_metric_choice(self, submission: ProjectSubmission, label_values: List[str]) -> None:
        if submission.primary_metric not in SUPPORTED_METRICS:
            raise RequestValidationError(f"primary_metric must be one of {', '.join(SUPPORTED_METRICS)}")
        if submission.positive_label is not None and submission.positive_label not in label_values:
            raise RequestValidationError(f"positive_label '{submission.positive_label}' is not one of the labels {label_values}")
        if len(label_values) == 2 and submission.primary_metric != "accuracy" and submission.positive_label is None:
            raise RequestValidationError(f"{submission.primary_metric} needs positive_label for a two-class problem")

    def _merged_settings(self, submission: ProjectSubmission) -> Dict[str, Any]:
        overrides, problems = validate_project_settings(submission.settings_overrides)
        merged = {**self.platform.settings.default_project_settings(), **overrides}
        problems += check_project_settings_consistency(merged)
        if problems:
            raise RequestValidationError("; ".join(problems))
        return merged

    @staticmethod
    def _validated_predictions(path: Optional[Path], row_count: int, label_values: List[str]) -> Optional[pd.Series]:
        if path is None:
            return None
        frame = read_csv_file(path, "the reference predictions")
        column = "prediction" if "prediction" in frame.columns else (frame.columns[0] if len(frame.columns) == 1 else None)
        if column is None:
            raise RequestValidationError("Reference predictions need a 'prediction' column")
        if len(frame) != row_count:
            raise RequestValidationError(f"Reference predictions have {len(frame)} rows; the reference data has {row_count}")
        predictions = label_strings(frame[column])
        unknown = sorted(set(predictions) - set(label_values))
        if unknown:
            raise RequestValidationError(f"Reference predictions contain values that are not labels: {unknown[:5]}")
        return predictions

    def _reference_sample(self, row_count: int) -> List[int]:
        maximum = self.platform.settings.monitoring.max_reference_rows
        if row_count <= maximum:
            return list(range(row_count))
        return sorted(pd.Series(range(row_count)).sample(n=maximum, random_state=42).tolist())

    def _unique_slug(self, name: str) -> str:
        base_slug = slugify(name)
        slug, suffix = base_slug, 2
        while self.platform.catalog.slug_exists(slug):
            slug, suffix = f"{base_slug}-{suffix}", suffix + 1
        return slug

    @staticmethod
    def _store_files(project_dir, staging_dir, reference, labels, submission, uploaded_predictions, requirements) -> None:
        project_dir.mkdir(parents=True, exist_ok=True)
        stored_reference = reference.reset_index(drop=True).copy()
        stored_reference[submission.target_column] = labels.reset_index(drop=True)
        stored_reference.to_csv(project_dir / "reference.csv", index=False)
        if uploaded_predictions is not None:
            pd.DataFrame({PREDICTION_COLUMN: uploaded_predictions.reset_index(drop=True)}).to_csv(
                project_dir / "reference_predictions.csv", index=False)
        if (staging_dir / "model").exists():
            shutil.move(str(staging_dir / "model"), project_dir / "model")
        if submission.training_script_path is not None:
            shutil.copy2(submission.training_script_path, project_dir / "train.py")
        (project_dir / "requirements.txt").write_text(requirements, encoding="utf-8")

    # ----- background finalization -----
    def _finalize_safely(self, project_id: int, user_provided_metrics: Dict[str, float]) -> None:
        catalog = self.platform.catalog
        try:
            self._finalize(project_id, user_provided_metrics)
        except Exception as error:
            log.exception("Setting up project %d failed", project_id)
            reason = str(error) if isinstance(error, SentinelError) else f"{type(error).__name__}: {error}"
            catalog.update_project(project_id, status="failed", status_reason=reason[:2000])
            project = catalog.get_project(project_id)
            self.platform.notifier.alert(self.platform.databases.get(project_id), project, "project", "critical",
                                         "Project setup failed", {"error": reason[:500]})

    def _finalize(self, project_id: int, user_provided_metrics: Dict[str, float]) -> None:
        platform = self.platform
        project = platform.catalog.get_project(project_id)
        project_dir = platform.settings.project_files_dir(project_id)
        stored_reference = read_csv_file(project_dir / "reference.csv", "the stored reference data")
        features = coerce_frame(stored_reference, project["feature_schema"])
        labels = label_strings(stored_reference[project["target_column"]])
        uploaded_path = project_dir / "reference_predictions.csv"
        uploaded = None
        if uploaded_path.exists():
            uploaded = label_strings(read_csv_file(uploaded_path, "reference predictions")[PREDICTION_COLUMN])

        version, run_id = 1, None
        if project["has_model"]:
            version, run_id = platform.registry.register_version(
                project["mlflow_model_name"], f"sentinelml/{project['slug']}", project_dir / "model",
                run_name="uploaded-v1", params={"source": "uploaded"},
                metrics={f"user_provided_{name}": value for name, value in user_provided_metrics.items()},
                tags={"sentinelml.project": project["slug"], "sentinelml.source": "uploaded"},
            )
        generated = None
        if project["has_model"] and platform.sandbox_available():
            generated = self._generate_reference_predictions(project, features, labels)
            if uploaded is not None:
                disagreement = float((generated["predictions"].values != uploaded.values).mean())
                if disagreement > MAX_PREDICTION_DISAGREEMENT:
                    raise RequestValidationError(
                        f"The uploaded reference predictions disagree with the model on {disagreement:.1%} of rows "
                        f"(more than {MAX_PREDICTION_DISAGREEMENT:.0%}); preprocessing probably differs between training and serving"
                    )
        if generated is None and uploaded is None:
            raise SandboxError("The sandbox became unavailable, so reference predictions could not be generated")
        predictions = generated["predictions"] if generated else uploaded
        metrics = generated["metrics"] if generated else {}
        reference_path = project_dir / "baselines" / f"v{version}.csv"
        row_count = write_baseline_file(reference_path, features, project["feature_schema"], predictions,
                                        project["target_column"], labels)
        platform.catalog.upsert_baseline({
            "project_id": project_id, "model_version": version, "reference_path": reference_path, "row_count": row_count,
            "predictions_source": "generated" if generated else "user-provided", "has_labels": True, "metrics": metrics,
        })
        platform.catalog.insert_model_version({
            "project_id": project_id, "version": version,
            "source": "uploaded" if project["has_model"] else "external",
            "stage": "production", "approval_status": "not_required",
            "deployment_status": "awaiting" if project["has_model"] else "deployed",
            "mlflow_run_id": run_id, "metrics": metrics, "user_provided_metrics": user_provided_metrics,
            "importance": generated["importance"] if generated else [],
        })
        if project["has_model"]:
            platform.registry.set_production_alias(project["mlflow_model_name"], version)
        else:
            platform.catalog.update_model_version(project_id, version, deployed_at=project["created_at"])
        platform.catalog.update_project(
            project_id, status="active", status_reason=None, baseline_version=version,
            deployed_version=None if project["has_model"] else version,
        )
        source = "generated in the sandbox" if generated else "user-provided"
        platform.databases.get(project_id).add_activity(
            "project", "info", f"Project active: baseline v{version} ready ({row_count} rows, predictions {source})",
            {"metrics": metrics},
        )
        log.info("Project %d is active (baseline v%d, %d rows)", project_id, version, row_count)

    def _generate_reference_predictions(self, project, features: pd.DataFrame, labels: pd.Series) -> Dict[str, Any]:
        platform = self.platform
        job = platform.sandbox.new_job(project["id"], "reference")
        try:
            reference = features.copy()
            reference[project["target_column"]] = labels.values
            reference.to_csv(job.input_dir / "reference.csv", index=False)
            shutil.copytree(platform.settings.project_files_dir(project["id"]) / "model", job.input_dir / "model")
            spec = sandbox_job_spec(project, "reference", model_dir="model", reference_file="reference.csv")
            result = platform.sandbox.run(job, project["id"], spec, platform.project_requirements(project["id"]),
                                          platform.settings.sandbox.predict_timeout_minutes)
            predictions = label_strings(read_csv_file(job.output_dir / "predictions.csv", "generated predictions")[PREDICTION_COLUMN])
        finally:
            platform.sandbox.cleanup(job)
        if len(predictions) != len(features):
            raise RequestValidationError(f"The model returned {len(predictions)} predictions for {len(features)} reference rows")
        unknown = sorted(set(predictions) - set(project["label_values"]))
        if unknown:
            raise RequestValidationError(f"The model predicts values that are not labels in the reference data: {unknown[:5]}")
        return {"predictions": predictions, "metrics": result.get("metrics") or {}, "importance": result.get("importance", [])}

    # ----- state changes -----
    def update_details(self, project: Dict[str, Any], name: str, description: str) -> Dict[str, Any]:
        name, description = name.strip(), description.strip()
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            raise RequestValidationError(f"Project name must be 1 to {MAX_NAME_LENGTH} characters")
        if len(description) > 2000:
            raise RequestValidationError("Description must be at most 2000 characters")
        self.platform.catalog.update_project_details(project["id"], name, description)
        self.platform.databases.get(project["id"]).add_activity("project", "info", "Project details updated")
        return self.platform.catalog.get_project(project["id"])

    def update_settings(self, project: Dict[str, Any], changes: Dict[str, Any]) -> Dict[str, Any]:
        clean, problems = validate_project_settings(changes)
        merged = {**project["settings"], **clean}
        problems += check_project_settings_consistency(merged)
        if merged.get("retraining_enabled") and not project["has_training_script"]:
            problems.append("Retraining needs a training script, which this project does not have")
        if problems:
            raise RequestValidationError("; ".join(problems))
        self.platform.catalog.update_project(project["id"], settings=merged)
        self.platform.databases.get(project["id"]).add_activity("project", "info", "Settings updated", clean)
        return self.platform.catalog.get_project(project["id"])

    def change_status(self, project: Dict[str, Any], action: str) -> Dict[str, Any]:
        allowed_from = STATUS_TRANSITIONS[action]
        if project["status"] not in allowed_from:
            raise ConflictError(f"Cannot {action} a project that is {project['status']}")
        new_status = {"pause": "paused", "resume": "active", "archive": "archived"}[action]
        self.platform.catalog.update_project(project["id"], status=new_status)
        self.platform.databases.get(project["id"]).add_activity("project", "info", f"Project {new_status}")
        return self.platform.catalog.get_project(project["id"])

    def regenerate_api_key(self, project: Dict[str, Any]) -> Dict[str, Any]:
        plain_key, key_hash, key_prefix = generate_api_key()
        self.platform.catalog.update_project(project["id"], api_key_hash=key_hash, api_key_prefix=key_prefix)
        self.platform.databases.get(project["id"]).add_activity("project", "warning", "API key regenerated; the old key stopped working")
        return {"project": self.platform.catalog.get_project(project["id"]), "api_key": plain_key}

    def delete(self, project: Dict[str, Any]) -> None:
        if project["status"] not in ("archived", "failed"):
            raise ConflictError("Only archived or failed projects can be deleted; archive it first")
        with self.platform.notifier.project_deletion(project["id"]):
            self.platform.databases.remove(project["id"])
            shutil.rmtree(self.platform.settings.project_files_dir(project["id"]), ignore_errors=True)
            self.platform.catalog.delete_project(project["id"])
            self.platform.baselines.invalidate(project["id"])
        log.info("Deleted project %d (%s); its MLflow model versions are kept", project["id"], project["name"])
