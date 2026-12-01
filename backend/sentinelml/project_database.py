"""Per-project database: events, labels, batch results, performance evaluations, rejections and activity."""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sentinelml.database import SqliteDatabase, from_json, row_to_dict, to_json, utc_now
from sentinelml.errors import ConflictError, NotFoundError

PROJECT_SCHEMA_VERSION_1 = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    model_version INTEGER NOT NULL,
    prediction_time TEXT NOT NULL,
    received_at TEXT NOT NULL,
    features TEXT NOT NULL,
    prediction TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    batch_number INTEGER,
    state TEXT NOT NULL DEFAULT 'pending'
);
CREATE INDEX IF NOT EXISTS idx_events_state ON events(state, model_version, id);
CREATE INDEX IF NOT EXISTS idx_events_batch ON events(batch_number);
CREATE INDEX IF NOT EXISTS idx_events_received ON events(received_at);
CREATE TABLE IF NOT EXISTS labels (
    event_id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    labelled_at TEXT NOT NULL,
    upload_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS label_uploads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uploaded_at TEXT NOT NULL,
    source TEXT NOT NULL,
    file_name TEXT,
    total_rows INTEGER NOT NULL DEFAULT 0,
    matched INTEGER NOT NULL DEFAULT 0,
    replaced INTEGER NOT NULL DEFAULT 0,
    unknown_event INTEGER NOT NULL DEFAULT 0,
    duplicate INTEGER NOT NULL DEFAULT 0,
    conflicting INTEGER NOT NULL DEFAULT 0,
    invalid_label INTEGER NOT NULL DEFAULT 0,
    problems TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS batches (
    batch_number INTEGER PRIMARY KEY,
    model_version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    first_event_time TEXT,
    last_event_time TEXT,
    n_events INTEGER NOT NULL,
    is_partial INTEGER NOT NULL,
    data_drift_status TEXT NOT NULL,
    prediction_drift_status TEXT NOT NULL,
    performance_status TEXT NOT NULL,
    global_psi REAL NOT NULL,
    js_divergence REAL NOT NULL,
    n_drifted INTEGER NOT NULL,
    n_features INTEGER NOT NULL,
    prediction_psi REAL,
    prediction_p REAL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS performance_evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluated_at TEXT NOT NULL,
    batch_number INTEGER,
    model_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    labelled_events INTEGER NOT NULL,
    window_predictions INTEGER NOT NULL,
    primary_metric TEXT NOT NULL,
    value REAL,
    baseline REAL,
    drop_value REAL,
    standard_error REAL,
    consecutive_critical INTEGER NOT NULL,
    metrics TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS rejected_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    event_id TEXT,
    reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    batch_number INTEGER,
    details TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_activity_created ON activity(created_at);
CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
"""

PROJECT_SCHEMA_VERSION_2 = """
ALTER TABLE events ADD COLUMN producer_id TEXT NOT NULL DEFAULT 'legacy';
CREATE INDEX IF NOT EXISTS idx_events_producer ON events(producer_id, received_at);
"""

PROJECT_SCHEMA_VERSION_3 = """
ALTER TABLE activity ADD COLUMN viewed_at TEXT;
CREATE INDEX IF NOT EXISTS idx_activity_critical ON activity(severity, created_at DESC, id DESC);
"""

PROJECT_SCHEMA_VERSION_4 = """
CREATE TABLE IF NOT EXISTS slack_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    activity_id INTEGER NOT NULL UNIQUE REFERENCES activity(id) ON DELETE CASCADE,
    destination_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_slack_deliveries_due ON slack_deliveries(status, next_attempt_at);
"""

SQL_VARIABLE_CHUNK = 500
REJECTED_EVENTS_KEPT = 1000
LABEL_UPLOAD_PROBLEMS_KEPT = 50
DELETE_CHUNK_ROWS = 5000
BATCH_SUMMARY_COLUMNS = (
    "batch_number, model_version, created_at, first_event_time, last_event_time, n_events, is_partial,"
    " data_drift_status, prediction_drift_status, performance_status, global_psi, js_divergence, n_drifted,"
    " n_features, prediction_psi, prediction_p, action"
)


def _chunks(items: Sequence[Any], size: int = SQL_VARIABLE_CHUNK) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _batch_summary(row: sqlite3.Row) -> Dict[str, Any]:
    summary = {column: row[column] for column in row.keys() if column != "payload"}
    summary["is_partial"] = bool(summary["is_partial"])
    return summary


class ProjectDatabase(SqliteDatabase):
    MIGRATIONS = ((1, PROJECT_SCHEMA_VERSION_1), (2, PROJECT_SCHEMA_VERSION_2), (3, PROJECT_SCHEMA_VERSION_3),
                  (4, PROJECT_SCHEMA_VERSION_4))
    REQUIRED_TABLES = ("events", "labels", "batches", "performance_evaluations", "activity", "slack_deliveries")

    # ----- events -----
    def insert_events(self, events: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        """Store validated events in one transaction.

        An event whose ID already exists with an identical payload is a harmless retry ("duplicate");
        the same ID with a different payload is refused ("conflicting").
        """
        received_at = utc_now()
        existing_hashes: Dict[str, str] = {}
        accepted: List[str] = []
        duplicates: List[str] = []
        conflicting: List[str] = []
        with self.transaction() as connection:
            for chunk in _chunks([event["event_id"] for event in events]):
                placeholders = ",".join("?" for _ in chunk)
                for row in connection.execute(
                    f"SELECT event_id, payload_hash FROM events WHERE event_id IN ({placeholders})", list(chunk)
                ):
                    existing_hashes[row["event_id"]] = row["payload_hash"]
            new_rows = []
            for event in events:
                known_hash = existing_hashes.get(event["event_id"])
                if known_hash is None:
                    existing_hashes[event["event_id"]] = event["payload_hash"]
                    accepted.append(event["event_id"])
                    new_rows.append((
                        event["event_id"], event["model_version"], event["prediction_time"], received_at,
                        to_json(event["features"]), event["prediction"], event["producer_id"], event["payload_hash"],
                    ))
                elif known_hash == event["payload_hash"]:
                    duplicates.append(event["event_id"])
                else:
                    conflicting.append(event["event_id"])
            connection.executemany(
                "INSERT INTO events (event_id, model_version, prediction_time, received_at, features, prediction,"
                " producer_id, payload_hash) VALUES (?,?,?,?,?,?,?,?)",
                new_rows,
            )
            self._increment(connection, "events_received", len(accepted))
            self._increment(connection, "events_duplicate", len(duplicates))
        return {"accepted": accepted, "duplicates": duplicates, "conflicting": conflicting}

    def pending_groups(self) -> List[Dict[str, Any]]:
        """Pending events per model version: count and oldest arrival time."""
        rows = self.read_all(
            "SELECT model_version, COUNT(*) AS pending, MIN(received_at) AS oldest_received_at FROM events"
            " WHERE state='pending' GROUP BY model_version ORDER BY MIN(id)"
        )
        return [dict(row) for row in rows]

    def claim_batch(self, model_version: int, limit: int) -> Tuple[int, List[Dict[str, Any]]]:
        """Assign the oldest pending events of one model version to a new batch number."""
        with self.transaction() as connection:
            next_number = connection.execute(
                "SELECT MAX(COALESCE((SELECT MAX(batch_number) FROM batches), 0),"
                " COALESCE((SELECT MAX(batch_number) FROM events), 0)) + 1"
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT id, event_id, prediction_time, features, prediction, producer_id FROM events"
                " WHERE state='pending' AND model_version=? ORDER BY id LIMIT ?",
                (model_version, limit),
            ).fetchall()
            for chunk in _chunks([row["id"] for row in rows]):
                placeholders = ",".join("?" for _ in chunk)
                connection.execute(
                    f"UPDATE events SET state='batched', batch_number=? WHERE id IN ({placeholders})",
                    (next_number, *chunk),
                )
        events = [
            {"event_id": row["event_id"], "producer_id": row["producer_id"], "prediction_time": row["prediction_time"],
             "features": from_json(row["features"], {}), "prediction": row["prediction"]}
            for row in rows
        ]
        return int(next_number), events

    def skip_pending(self, model_version: int) -> int:
        """Exclude pending events of a version that will never fill a batch (it is no longer deployed)."""
        with self.transaction() as connection:
            return connection.execute(
                "UPDATE events SET state='skipped' WHERE state='pending' AND model_version=?", (model_version,)
            ).rowcount

    def event_counts(self) -> Dict[str, Any]:
        row = self.read_one(
            "SELECT COUNT(*) AS stored, SUM(state='pending') AS pending, SUM(state='skipped') AS skipped,"
            " MAX(received_at) AS last_received_at FROM events"
        )
        counters = self.counters()
        return {
            "stored": int(row["stored"] or 0),
            "pending": int(row["pending"] or 0),
            "skipped": int(row["skipped"] or 0),
            "last_received_at": row["last_received_at"],
            "received_total": counters.get("events_received", 0),
            "duplicate_total": counters.get("events_duplicate", 0),
            "rejected_total": counters.get("events_rejected", 0),
        }

    def producer_counts(self) -> List[Dict[str, Any]]:
        rows = self.read_all(
            "SELECT producer_id, COUNT(*) AS stored_events, MAX(received_at) AS last_received_at"
            " FROM events GROUP BY producer_id ORDER BY producer_id"
        )
        return [dict(row) for row in rows]

    def traffic_counts(self, start: str, end: str) -> Dict[str, Any]:
        rows = self.read_all(
            "SELECT CAST((strftime('%s', received_at) - strftime('%s', ?)) / 60 AS INTEGER) AS bucket,"
            " COUNT(*) AS events FROM events WHERE received_at >= ? AND received_at < ?"
            " GROUP BY bucket ORDER BY bucket",
            (start, start, end),
        )
        latest = self.read_one("SELECT MAX(received_at) AS last_received_at FROM events")
        return {"buckets": [dict(row) for row in rows], "last_received_at": latest["last_received_at"]}

    def labelled_window(self, model_version: int, since: str, limit: int) -> List[Dict[str, Any]]:
        """Most recent labelled predictions of one model version (newest first)."""
        rows = self.read_all(
            "SELECT e.prediction, l.label FROM events e JOIN labels l ON l.event_id = e.event_id"
            " WHERE e.model_version=? AND e.state != 'skipped' AND e.received_at >= ? ORDER BY e.id DESC LIMIT ?",
            (model_version, since, limit),
        )
        return [dict(row) for row in rows]

    def labelled_events_since_batch(self, model_version: int, first_batch: int, limit: int) -> List[Dict[str, Any]]:
        """Labelled events (features, label) of one model version from `first_batch` onwards, newest first."""
        rows = self.read_all(
            "SELECT e.features, l.label FROM events e JOIN labels l ON l.event_id = e.event_id"
            " WHERE e.model_version=? AND e.batch_number >= ? ORDER BY e.id DESC LIMIT ?",
            (model_version, first_batch, limit),
        )
        return [{"features": from_json(row["features"], {}), "label": row["label"]} for row in rows]

    def count_labelled_since_batch(self, model_version: int, first_batch: int) -> int:
        row = self.read_one(
            "SELECT COUNT(*) AS total FROM events e JOIN labels l ON l.event_id = e.event_id"
            " WHERE e.model_version=? AND e.batch_number >= ?",
            (model_version, first_batch),
        )
        return int(row["total"])

    def batch_labels(self, batch_number: int) -> List[Dict[str, Any]]:
        rows = self.read_all(
            "SELECT e.prediction, l.label FROM events e LEFT JOIN labels l ON l.event_id = e.event_id"
            " WHERE e.batch_number=?",
            (batch_number,),
        )
        return [dict(row) for row in rows]

    def label_coverage_by_batch(self, batch_numbers: Sequence[int]) -> Dict[int, Dict[str, int]]:
        coverage: Dict[int, Dict[str, int]] = {}
        for chunk in _chunks(list(batch_numbers)):
            placeholders = ",".join("?" for _ in chunk)
            for row in self.read_all(
                "SELECT e.batch_number, COUNT(*) AS events, COUNT(l.event_id) AS labelled,"
                " SUM(CASE WHEN l.label = e.prediction THEN 1 ELSE 0 END) AS correct"
                f" FROM events e LEFT JOIN labels l ON l.event_id = e.event_id WHERE e.batch_number IN ({placeholders})"
                " GROUP BY e.batch_number",
                list(chunk),
            ):
                coverage[int(row["batch_number"])] = {
                    "events": int(row["events"]), "labelled": int(row["labelled"]), "correct": int(row["correct"] or 0)
                }
        return coverage

    # ----- labels -----
    def apply_labels(
        self, rows: Sequence[Tuple[str, str]], replace: bool, source: str, file_name: Optional[str],
        invalid_rows: Sequence[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Match (event_id, label) rows to stored events. Every row lands in exactly one outcome bucket."""
        outcome = {"matched": 0, "replaced": 0, "unknown_event": 0, "duplicate": 0, "conflicting": 0,
                   "invalid_label": len(invalid_rows)}
        problems: List[Dict[str, Any]] = list(invalid_rows[:LABEL_UPLOAD_PROBLEMS_KEPT])
        labelled_at = utc_now()
        with self.transaction() as connection:
            upload_id = connection.execute(
                "INSERT INTO label_uploads (uploaded_at, source, file_name) VALUES (?,?,?)",
                (labelled_at, source, file_name),
            ).lastrowid
            known_events, existing_labels = self._lookup_events_and_labels(connection, [event_id for event_id, _ in rows])
            seen_in_upload: set = set()
            for event_id, label in rows:
                problem = None
                if event_id in seen_in_upload:
                    outcome["duplicate"] += 1
                    problem = "event_id appears more than once in this upload"
                elif event_id not in known_events:
                    outcome["unknown_event"] += 1
                    problem = "no stored event with this event_id"
                elif event_id in existing_labels and existing_labels[event_id] == label:
                    outcome["duplicate"] += 1
                elif event_id in existing_labels and not replace:
                    outcome["conflicting"] += 1
                    problem = f"already labelled '{existing_labels[event_id]}'; use replace to correct it"
                else:
                    outcome["replaced" if event_id in existing_labels else "matched"] += 1
                    connection.execute(
                        "INSERT OR REPLACE INTO labels (event_id, label, labelled_at, upload_id) VALUES (?,?,?,?)",
                        (event_id, label, labelled_at, upload_id),
                    )
                    existing_labels[event_id] = label
                seen_in_upload.add(event_id)
                if problem and len(problems) < LABEL_UPLOAD_PROBLEMS_KEPT:
                    problems.append({"event_id": event_id, "label": label, "problem": problem})
            total_rows = len(rows) + len(invalid_rows)
            connection.execute(
                "UPDATE label_uploads SET total_rows=?, matched=?, replaced=?, unknown_event=?, duplicate=?,"
                " conflicting=?, invalid_label=?, problems=? WHERE id=?",
                (total_rows, outcome["matched"], outcome["replaced"], outcome["unknown_event"], outcome["duplicate"],
                 outcome["conflicting"], outcome["invalid_label"], to_json(problems), upload_id),
            )
        return {"upload_id": upload_id, "total_rows": total_rows, **outcome, "problems": problems}

    @staticmethod
    def _lookup_events_and_labels(connection: sqlite3.Connection, event_ids: Sequence[str]) -> Tuple[set, Dict[str, str]]:
        known_events: set = set()
        existing_labels: Dict[str, str] = {}
        unique_ids = list(dict.fromkeys(event_ids))
        for chunk in _chunks(unique_ids):
            placeholders = ",".join("?" for _ in chunk)
            known_events.update(
                row["event_id"] for row in connection.execute(
                    f"SELECT event_id FROM events WHERE event_id IN ({placeholders})", list(chunk)
                )
            )
            existing_labels.update(
                {row["event_id"]: row["label"] for row in connection.execute(
                    f"SELECT event_id, label FROM labels WHERE event_id IN ({placeholders})", list(chunk)
                )}
            )
        return known_events, existing_labels

    def label_summary(self) -> Dict[str, Any]:
        totals = self.read_one(
            "SELECT COUNT(*) AS events, COUNT(l.event_id) AS labelled FROM events e"
            " LEFT JOIN labels l ON l.event_id = e.event_id WHERE e.state != 'skipped'"
        )
        uploads = self.read_all("SELECT * FROM label_uploads ORDER BY id DESC LIMIT 20")
        return {
            "events": int(totals["events"]),
            "labelled": int(totals["labelled"]),
            "uploads": [row_to_dict(row, {"problems": []}) for row in uploads],
        }

    # ----- batches -----
    def insert_batch(self, batch: Dict[str, Any]) -> None:
        self.write(
            "INSERT OR REPLACE INTO batches (batch_number, model_version, created_at, first_event_time, last_event_time,"
            " n_events, is_partial, data_drift_status, prediction_drift_status, performance_status, global_psi,"
            " js_divergence, n_drifted, n_features, prediction_psi, prediction_p, action, payload)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                batch["batch_number"], batch["model_version"], batch.get("created_at") or utc_now(),
                batch.get("first_event_time"), batch.get("last_event_time"), batch["n_events"],
                int(batch["is_partial"]), batch["data_drift_status"], batch["prediction_drift_status"],
                batch["performance_status"], batch["global_psi"], batch["js_divergence"], batch["n_drifted"],
                batch["n_features"], batch.get("prediction_psi"), batch.get("prediction_p"), batch["action"],
                to_json(batch["payload"]),
            ),
        )

    def update_batch_action(self, batch_number: int, action: str) -> None:
        self.write("UPDATE batches SET action=? WHERE batch_number=?", (action, batch_number))

    def list_batches(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        rows = self.read_all(
            f"SELECT {BATCH_SUMMARY_COLUMNS} FROM batches ORDER BY batch_number DESC LIMIT ? OFFSET ?", (limit, offset)
        )
        return [_batch_summary(row) for row in rows]

    def get_batch(self, batch_number: int) -> Optional[Dict[str, Any]]:
        row = self.read_one("SELECT * FROM batches WHERE batch_number=?", (batch_number,))
        if row is None:
            return None
        batch = _batch_summary(row)
        batch["payload"] = from_json(row["payload"], {})
        return batch

    def latest_batch(self) -> Optional[Dict[str, Any]]:
        row = self.read_one(f"SELECT {BATCH_SUMMARY_COLUMNS} FROM batches ORDER BY batch_number DESC LIMIT 1")
        return _batch_summary(row) if row else None

    def batch_counts(self) -> Dict[str, int]:
        row = self.read_one(
            "SELECT COUNT(*) AS total, SUM(data_drift_status != 'healthy') AS drift_events,"
            " SUM(data_drift_status = 'critical') AS critical FROM batches"
        )
        return {"total": int(row["total"] or 0), "drift_events": int(row["drift_events"] or 0),
                "critical": int(row["critical"] or 0)}

    def batch_series(self, limit: int = 300) -> List[Dict[str, Any]]:
        """Compact per-batch series for charts, oldest first."""
        rows = self.read_all(
            "SELECT batch_number, model_version, created_at, data_drift_status, prediction_drift_status,"
            " performance_status, global_psi, prediction_psi, is_partial, payload"
            " FROM (SELECT * FROM batches ORDER BY batch_number DESC LIMIT ?) ORDER BY batch_number",
            (limit,),
        )
        series = []
        for row in rows:
            payload = from_json(row["payload"], {})
            series.append({
                **{column: row[column] for column in row.keys() if column != "payload"},
                "features": {
                    name: {"psi": scores["psi"], "p_value": scores["p_value"]}
                    for name, scores in payload.get("features", {}).items()
                },
            })
        return series

    def recent_data_drift_statuses(self, limit: int) -> List[Tuple[int, str]]:
        rows = self.read_all(
            "SELECT batch_number, data_drift_status FROM batches ORDER BY batch_number DESC LIMIT ?", (limit,)
        )
        return [(int(row["batch_number"]), row["data_drift_status"]) for row in rows]

    # ----- performance -----
    def insert_performance_evaluation(self, evaluation: Dict[str, Any]) -> None:
        self.write(
            "INSERT INTO performance_evaluations (evaluated_at, batch_number, model_version, status, labelled_events,"
            " window_predictions, primary_metric, value, baseline, drop_value, standard_error, consecutive_critical,"
            " metrics) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                utc_now(), evaluation.get("batch_number"), evaluation["model_version"], evaluation["status"],
                evaluation["labelled_events"], evaluation["window_predictions"], evaluation["primary_metric"],
                evaluation.get("value"), evaluation.get("baseline"), evaluation.get("drop"),
                evaluation.get("standard_error"), evaluation["consecutive_critical"], to_json(evaluation.get("metrics", {})),
            ),
        )

    def latest_performance_evaluation(self, model_version: Optional[int] = None) -> Optional[Dict[str, Any]]:
        if model_version is None:
            row = self.read_one("SELECT * FROM performance_evaluations ORDER BY id DESC LIMIT 1")
        else:
            row = self.read_one(
                "SELECT * FROM performance_evaluations WHERE model_version=? ORDER BY id DESC LIMIT 1", (model_version,)
            )
        return row_to_dict(row, {"metrics": {}})

    def batch_performance_evaluated_at(self, batch_number: int, model_version: int) -> Optional[str]:
        row = self.read_one(
            "SELECT evaluated_at FROM performance_evaluations WHERE batch_number=? AND model_version=?"
            " ORDER BY id DESC LIMIT 1", (batch_number, model_version)
        )
        return row["evaluated_at"] if row else None

    def performance_series(self, limit: int = 300) -> List[Dict[str, Any]]:
        rows = self.read_all(
            "SELECT * FROM (SELECT * FROM performance_evaluations ORDER BY id DESC LIMIT ?) ORDER BY id", (limit,)
        )
        return [row_to_dict(row, {"metrics": {}}) for row in rows]

    def first_batch_of_performance_streak(self, model_version: int) -> Optional[int]:
        """Batch number where the current run of non-healthy performance evaluations began."""
        rows = self.read_all(
            "SELECT batch_number, status FROM performance_evaluations WHERE model_version=? AND batch_number IS NOT NULL"
            " ORDER BY id DESC LIMIT 500",
            (model_version,),
        )
        first_batch = None
        for row in rows:
            if row["status"] in ("warning", "critical"):
                first_batch = row["batch_number"]
            else:
                break
        return first_batch

    # ----- rejected events -----
    def record_rejections(self, rejections: Sequence[Tuple[Optional[str], str]]) -> None:
        if not rejections:
            return
        received_at = utc_now()
        with self.transaction() as connection:
            connection.executemany(
                "INSERT INTO rejected_events (received_at, event_id, reason) VALUES (?,?,?)",
                [(received_at, event_id, reason) for event_id, reason in rejections],
            )
            connection.execute(
                "DELETE FROM rejected_events WHERE id <= (SELECT MAX(id) FROM rejected_events) - ?", (REJECTED_EVENTS_KEPT,)
            )
            self._increment(connection, "events_rejected", len(rejections))

    def recent_rejections(self, limit: int = 50) -> List[Dict[str, Any]]:
        return [dict(row) for row in self.read_all("SELECT * FROM rejected_events ORDER BY id DESC LIMIT ?", (limit,))]

    def rejection_reasons(self) -> List[Dict[str, Any]]:
        rows = self.read_all(
            "SELECT reason, COUNT(*) AS occurrences FROM rejected_events GROUP BY reason ORDER BY occurrences DESC LIMIT 20"
        )
        return [dict(row) for row in rows]

    # ----- activity -----
    def add_activity(
        self, kind: str, severity: str, title: str, details: Optional[Dict[str, Any]] = None,
        batch_number: Optional[int] = None, slack_destination_hash: Optional[str] = None,
    ) -> None:
        now = utc_now()
        with self.transaction() as connection:
            activity_id = connection.execute(
                "INSERT INTO activity (created_at, kind, severity, title, batch_number, details) VALUES (?,?,?,?,?,?)",
                (now, kind, severity, title, batch_number, to_json(details or {})),
            ).lastrowid
            if slack_destination_hash:
                connection.execute(
                    "INSERT INTO slack_deliveries (activity_id, destination_hash, status, next_attempt_at, updated_at)"
                    " VALUES (?,?,'pending',?,?)", (activity_id, slack_destination_hash, now, now),
                )

    def due_slack_deliveries(self, now: str, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self.read_all(
            "SELECT d.*, a.title, a.severity, a.details FROM slack_deliveries d"
            " JOIN activity a ON a.id=d.activity_id"
            " WHERE d.status='pending' AND d.next_attempt_at<=? ORDER BY d.id LIMIT ?", (now, limit),
        )
        return [row_to_dict(row, {"details": {}}) for row in rows]

    def due_slack_delivery(self, delivery_id: int, now: str) -> Optional[Dict[str, Any]]:
        return row_to_dict(self.read_one(
            "SELECT d.*, a.title, a.severity, a.details FROM slack_deliveries d"
            " JOIN activity a ON a.id=d.activity_id"
            " WHERE d.id=? AND d.status='pending' AND d.next_attempt_at<=?", (delivery_id, now),
        ), {"details": {}})

    def record_slack_delivery(self, delivery_id: int, status: str, attempts: int, next_attempt_at: str,
                              error: Optional[str]) -> None:
        self.write(
            "UPDATE slack_deliveries SET status=?, attempts=?, next_attempt_at=?, updated_at=?, last_error=?"
            " WHERE id=? AND status='pending'",
            (status, attempts, next_attempt_at, utc_now(), error, delivery_id),
        )

    def fail_pending_slack_deliveries(self) -> None:
        self.write(
            "UPDATE slack_deliveries SET status='failed', updated_at=?, last_error=? WHERE status='pending'",
            (utc_now(), "Slack destination changed or was removed"),
        )

    def slack_delivery_status(self, destination_hash: Optional[str], offset: int = 0, limit: int = 20) -> Dict[str, Any]:
        counts = self.read_one(
            "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE status='pending') AS pending,"
            " COUNT(*) FILTER (WHERE status='failed') AS failed FROM slack_deliveries"
        )
        rows = self.read_all(
            "SELECT d.id, d.status, d.attempts, d.updated_at, d.last_error, a.title, a.created_at,"
            " CASE WHEN d.status='failed' AND d.destination_hash=? THEN 1 ELSE 0 END AS retryable"
            " FROM slack_deliveries d JOIN activity a ON a.id=d.activity_id ORDER BY d.id DESC LIMIT ? OFFSET ?",
            (destination_hash, limit, offset),
        )
        return {"total": int(counts["total"]), "pending": int(counts["pending"]), "failed": int(counts["failed"]),
                "deliveries": [{**dict(row), "retryable": bool(row["retryable"])} for row in rows]}

    def retry_slack_delivery(self, delivery_id: int, destination_hash: str) -> None:
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT status, destination_hash FROM slack_deliveries WHERE id=?", (delivery_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError("Slack delivery not found")
            if row["status"] != "failed":
                raise ConflictError("Only failed Slack deliveries can be retried")
            if row["destination_hash"] != destination_hash:
                raise ConflictError("This alert belongs to a previous Slack destination and cannot be retried")
            now = utc_now()
            connection.execute(
                "UPDATE slack_deliveries SET status='pending', attempts=0, next_attempt_at=?, updated_at=?, last_error=NULL"
                " WHERE id=?", (now, now, delivery_id),
            )

    def list_activity(self, limit: int = 100, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        if kind:
            rows = self.read_all("SELECT * FROM activity WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit))
        else:
            rows = self.read_all("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,))
        return [row_to_dict(row, {"details": {}}) for row in rows]

    def critical_alerts(self, limit: int) -> List[Dict[str, Any]]:
        rows = self.read_all(
            "SELECT id, created_at, kind, severity, title, batch_number, details, viewed_at"
            " FROM activity WHERE severity='critical' ORDER BY created_at DESC, id DESC LIMIT ?", (limit,)
        )
        return [row_to_dict(row, {"details": {}}) for row in rows]

    def critical_alert_counts(self) -> Dict[str, int]:
        row = self.read_one(
            "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE viewed_at IS NULL) AS unread"
            " FROM activity WHERE severity='critical'"
        )
        return {"total": int(row["total"]), "unread": int(row["unread"])}

    def view_critical_alert(self, activity_id: int) -> None:
        with self.transaction() as connection:
            cursor = connection.execute(
                "UPDATE activity SET viewed_at=COALESCE(viewed_at, ?) WHERE id=? AND severity='critical'",
                (utc_now(), activity_id),
            )
            if cursor.rowcount == 0:
                raise NotFoundError(f"Critical alert {activity_id} not found")

    def latest_critical_alert_id(self) -> int:
        row = self.read_one("SELECT COALESCE(MAX(id), 0) AS latest FROM activity WHERE severity='critical'")
        return int(row["latest"])

    def view_all_critical_alerts(self, up_to_id: int) -> None:
        self.write(
            "UPDATE activity SET viewed_at=? WHERE severity='critical' AND viewed_at IS NULL AND id<=?",
            (utc_now(), up_to_id),
        )

    def last_activity(self, kind: str, title_prefix: str) -> Optional[Dict[str, Any]]:
        row = self.read_one(
            "SELECT * FROM activity WHERE kind=? AND title LIKE ? ORDER BY id DESC LIMIT 1", (kind, f"{title_prefix}%")
        )
        return row_to_dict(row, {"details": {}})

    # ----- counters -----
    @staticmethod
    def _increment(connection: sqlite3.Connection, name: str, amount: int) -> None:
        if amount:
            connection.execute(
                "INSERT INTO counters (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = value + ?",
                (name, amount, amount),
            )

    def counters(self) -> Dict[str, int]:
        return {row["name"]: int(row["value"]) for row in self.read_all("SELECT name, value FROM counters")}

    # ----- retention -----
    def delete_expired(self, event_cutoff: str, result_cutoff: str) -> Dict[str, int]:
        """Delete expired events (and their labels) in chunks, then expired results."""
        deleted_events = 0
        while True:
            with self.transaction() as connection:
                expired_ids = [
                    row["event_id"] for row in connection.execute(
                        "SELECT event_id FROM events WHERE received_at < ? LIMIT ?", (event_cutoff, DELETE_CHUNK_ROWS)
                    )
                ]
                if not expired_ids:
                    break
                for chunk in _chunks(expired_ids):
                    placeholders = ",".join("?" for _ in chunk)
                    connection.execute(f"DELETE FROM labels WHERE event_id IN ({placeholders})", list(chunk))
                    connection.execute(f"DELETE FROM events WHERE event_id IN ({placeholders})", list(chunk))
                deleted_events += len(expired_ids)
        with self.transaction() as connection:
            deleted_batches = connection.execute("DELETE FROM batches WHERE created_at < ?", (result_cutoff,)).rowcount
            connection.execute("DELETE FROM performance_evaluations WHERE evaluated_at < ?", (result_cutoff,))
            connection.execute("DELETE FROM activity WHERE created_at < ?", (result_cutoff,))
            connection.execute("DELETE FROM label_uploads WHERE uploaded_at < ?", (event_cutoff,))
        return {"events": deleted_events, "batches": deleted_batches}
