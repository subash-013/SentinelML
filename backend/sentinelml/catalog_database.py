"""Catalog database: projects, model versions, baselines and retraining requests (one file per instance)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sentinelml.database import SqliteDatabase, row_to_dict, to_json, utc_now
from sentinelml.errors import ConflictError

CATALOG_SCHEMA_VERSION_1 = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    status_reason TEXT,
    target_column TEXT NOT NULL,
    label_values TEXT NOT NULL,
    positive_label TEXT,
    primary_metric TEXT NOT NULL,
    feature_schema TEXT NOT NULL,
    settings TEXT NOT NULL,
    training_parameters TEXT NOT NULL DEFAULT '{}',
    has_model INTEGER NOT NULL,
    has_training_script INTEGER NOT NULL,
    mlflow_model_name TEXT,
    api_key_hash TEXT NOT NULL,
    api_key_prefix TEXT NOT NULL,
    deployed_version INTEGER,
    baseline_version INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_versions (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    source TEXT NOT NULL,
    stage TEXT NOT NULL,
    approval_status TEXT NOT NULL,
    deployment_status TEXT NOT NULL,
    deployment_detail TEXT,
    mlflow_run_id TEXT,
    metrics TEXT NOT NULL DEFAULT '{}',
    user_provided_metrics TEXT NOT NULL DEFAULT '{}',
    comparison TEXT,
    importance TEXT NOT NULL DEFAULT '[]',
    retraining_request_id INTEGER,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    deployed_at TEXT,
    PRIMARY KEY (project_id, version)
);
CREATE TABLE IF NOT EXISTS baselines (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    model_version INTEGER NOT NULL,
    reference_path TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    predictions_source TEXT NOT NULL,
    has_labels INTEGER NOT NULL,
    metrics TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, model_version)
);
CREATE TABLE IF NOT EXISTS retraining_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trigger TEXT NOT NULL,
    trigger_batch INTEGER NOT NULL,
    data_since_batch INTEGER NOT NULL,
    model_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    labelled_events INTEGER NOT NULL DEFAULT 0,
    candidate_version INTEGER,
    sandbox_job_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_retraining_project ON retraining_requests(project_id, id);
"""

PROJECT_JSON_COLUMNS = {"label_values": [], "feature_schema": [], "settings": {}, "training_parameters": {}}
MODEL_JSON_COLUMNS = {"metrics": {}, "user_provided_metrics": {}, "comparison": None, "importance": []}
BASELINE_JSON_COLUMNS = {"metrics": {}}
OPEN_RETRAINING_STATUSES = ("requested", "waiting_for_labels", "training")

UPDATABLE_PROJECT_COLUMNS = frozenset(
    {"status", "status_reason", "settings", "training_parameters", "api_key_hash", "api_key_prefix",
     "deployed_version", "baseline_version", "mlflow_model_name", "description"}
)
UPDATABLE_MODEL_COLUMNS = frozenset(
    {"stage", "approval_status", "deployment_status", "deployment_detail", "mlflow_run_id", "metrics", "comparison",
     "importance", "decided_at", "decided_by", "deployed_at"}
)
UPDATABLE_REQUEST_COLUMNS = frozenset({"status", "detail", "labelled_events", "candidate_version", "sandbox_job_id"})


def _assignments(fields: Dict[str, Any], allowed: frozenset, json_columns: Dict[str, Any]) -> tuple[str, list]:
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Cannot update unknown column(s): {', '.join(sorted(unknown))}")
    values = [to_json(value) if column in json_columns else value for column, value in fields.items()]
    return ", ".join(f"{column}=?" for column in fields), values


class CatalogDatabase(SqliteDatabase):
    MIGRATIONS = ((1, CATALOG_SCHEMA_VERSION_1),)
    REQUIRED_TABLES = ("projects", "model_versions", "baselines", "retraining_requests")

    # ----- projects -----
    def insert_project(self, record: Dict[str, Any]) -> int:
        now = utc_now()
        return self.write(
            "INSERT INTO projects (name, slug, description, status, status_reason, target_column, label_values,"
            " positive_label, primary_metric, feature_schema, settings, training_parameters, has_model,"
            " has_training_script, mlflow_model_name, api_key_hash, api_key_prefix, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                record["name"], record["slug"], record.get("description", ""), record["status"],
                record.get("status_reason"), record["target_column"],
                to_json(record["label_values"]), record.get("positive_label"), record["primary_metric"],
                to_json(record["feature_schema"]), to_json(record["settings"]),
                to_json(record.get("training_parameters", {})), int(record["has_model"]),
                int(record["has_training_script"]), record.get("mlflow_model_name"), record["api_key_hash"],
                record["api_key_prefix"], now, now,
            ),
        )

    def update_project(self, project_id: int, **fields: Any) -> None:
        if not fields:
            return
        assignments, values = _assignments(fields, UPDATABLE_PROJECT_COLUMNS, PROJECT_JSON_COLUMNS)
        self.write(f"UPDATE projects SET {assignments}, updated_at=? WHERE id=?", (*values, utc_now(), project_id))

    def update_project_details(self, project_id: int, name: str, description: str) -> None:
        with self.transaction() as connection:
            existing = connection.execute("SELECT id FROM projects WHERE name=? AND id!=?", (name, project_id)).fetchone()
            if existing:
                raise ConflictError(f"A project named '{name}' already exists")
            connection.execute("UPDATE projects SET name=?, description=?, updated_at=? WHERE id=?",
                               (name, description, utc_now(), project_id))

    def get_project(self, project_id: int) -> Optional[Dict[str, Any]]:
        return row_to_dict(self.read_one("SELECT * FROM projects WHERE id=?", (project_id,)), PROJECT_JSON_COLUMNS)

    def find_project_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        return row_to_dict(self.read_one("SELECT * FROM projects WHERE name=?", (name,)), PROJECT_JSON_COLUMNS)

    def list_projects(self, include_archived: bool = True) -> List[Dict[str, Any]]:
        condition = "" if include_archived else "WHERE status != 'archived'"
        rows = self.read_all(f"SELECT * FROM projects {condition} ORDER BY id")
        return [row_to_dict(row, PROJECT_JSON_COLUMNS) for row in rows]

    def count_counted_projects(self) -> int:
        """Projects that count towards the instance limit (archived and failed ones do not)."""
        row = self.read_one("SELECT COUNT(*) AS total FROM projects WHERE status IN ('draft', 'active', 'paused')")
        return int(row["total"])

    def slug_exists(self, slug: str) -> bool:
        return self.read_one("SELECT 1 FROM projects WHERE slug=?", (slug,)) is not None

    def delete_project(self, project_id: int) -> None:
        self.write("DELETE FROM projects WHERE id=?", (project_id,))

    # ----- model versions -----
    def insert_model_version(self, record: Dict[str, Any]) -> None:
        self.write(
            "INSERT INTO model_versions (project_id, version, source, stage, approval_status, deployment_status,"
            " mlflow_run_id, metrics, user_provided_metrics, comparison, importance, retraining_request_id, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                record["project_id"], record["version"], record["source"], record["stage"], record["approval_status"],
                record["deployment_status"], record.get("mlflow_run_id"), to_json(record.get("metrics", {})),
                to_json(record.get("user_provided_metrics", {})),
                to_json(record["comparison"]) if record.get("comparison") is not None else None,
                to_json(record.get("importance", [])), record.get("retraining_request_id"), utc_now(),
            ),
        )

    def update_model_version(self, project_id: int, version: int, **fields: Any) -> None:
        if not fields:
            return
        assignments, values = _assignments(fields, UPDATABLE_MODEL_COLUMNS, MODEL_JSON_COLUMNS)
        self.write(f"UPDATE model_versions SET {assignments} WHERE project_id=? AND version=?", (*values, project_id, version))

    def get_model_version(self, project_id: int, version: int) -> Optional[Dict[str, Any]]:
        row = self.read_one("SELECT * FROM model_versions WHERE project_id=? AND version=?", (project_id, version))
        return row_to_dict(row, MODEL_JSON_COLUMNS)

    def list_model_versions(self, project_id: int) -> List[Dict[str, Any]]:
        rows = self.read_all("SELECT * FROM model_versions WHERE project_id=? ORDER BY version", (project_id,))
        return [row_to_dict(row, MODEL_JSON_COLUMNS) for row in rows]

    # ----- baselines -----
    def upsert_baseline(self, record: Dict[str, Any]) -> None:
        self.write(
            "INSERT OR REPLACE INTO baselines (project_id, model_version, reference_path, row_count, predictions_source,"
            " has_labels, metrics, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                record["project_id"], record["model_version"], str(record["reference_path"]), record["row_count"],
                record["predictions_source"], int(record["has_labels"]), to_json(record.get("metrics", {})), utc_now(),
            ),
        )

    def get_baseline(self, project_id: int, model_version: int) -> Optional[Dict[str, Any]]:
        row = self.read_one(
            "SELECT * FROM baselines WHERE project_id=? AND model_version=?", (project_id, model_version)
        )
        return row_to_dict(row, BASELINE_JSON_COLUMNS)

    def baseline_versions(self, project_id: int) -> List[int]:
        rows = self.read_all("SELECT model_version FROM baselines WHERE project_id=? ORDER BY model_version", (project_id,))
        return [int(row["model_version"]) for row in rows]

    # ----- retraining requests -----
    def insert_retraining_request(self, record: Dict[str, Any]) -> int:
        now = utc_now()
        return self.write(
            "INSERT INTO retraining_requests (project_id, trigger, trigger_batch, data_since_batch, model_version, status,"
            " detail, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                record["project_id"], record["trigger"], record["trigger_batch"], record["data_since_batch"],
                record["model_version"], record["status"], record.get("detail"), now, now,
            ),
        )

    def update_retraining_request(self, request_id: int, **fields: Any) -> None:
        if not fields:
            return
        assignments, values = _assignments(fields, UPDATABLE_REQUEST_COLUMNS, {})
        self.write(f"UPDATE retraining_requests SET {assignments}, updated_at=? WHERE id=?", (*values, utc_now(), request_id))

    def get_retraining_request(self, request_id: int) -> Optional[Dict[str, Any]]:
        return row_to_dict(self.read_one("SELECT * FROM retraining_requests WHERE id=?", (request_id,)), {})

    def open_retraining_request(self, project_id: int) -> Optional[Dict[str, Any]]:
        placeholders = ",".join("?" for _ in OPEN_RETRAINING_STATUSES)
        row = self.read_one(
            f"SELECT * FROM retraining_requests WHERE project_id=? AND status IN ({placeholders}) ORDER BY id DESC LIMIT 1",
            (project_id, *OPEN_RETRAINING_STATUSES),
        )
        return row_to_dict(row, {})

    def latest_retraining_request(self, project_id: int) -> Optional[Dict[str, Any]]:
        row = self.read_one("SELECT * FROM retraining_requests WHERE project_id=? ORDER BY id DESC LIMIT 1", (project_id,))
        return row_to_dict(row, {})

    def list_retraining_requests(self, project_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.read_all(
            "SELECT * FROM retraining_requests WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, limit)
        )
        return [row_to_dict(row, {}) for row in rows]

    def fail_interrupted_work(self, reason: str) -> Dict[str, int]:
        """After a restart, mark work that was in progress as failed so nothing pretends to still run."""
        now = utc_now()
        with self.transaction() as connection:
            requests = connection.execute(
                "UPDATE retraining_requests SET status='failed', detail=?, updated_at=? WHERE status IN ('training', 'requested')",
                (reason, now),
            ).rowcount
            projects = connection.execute(
                "UPDATE projects SET status='failed', status_reason=?, updated_at=? WHERE status='draft'", (reason, now)
            ).rowcount
        return {"retraining_requests": requests, "projects": projects}
