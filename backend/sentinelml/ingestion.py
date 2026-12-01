"""Event ingestion: validate events against the project schema and store them (rules R3)."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sentinelml.catalog_database import CatalogDatabase
from sentinelml.errors import ConflictError, RequestValidationError, StorageFullError
from sentinelml.project_database import ProjectDatabase
from sentinelml.schema import validate_event_features
from sentinelml.settings import Settings

log = logging.getLogger("sentinelml.ingestion")
ACCEPTING_STATUSES = ("active", "paused")
MAX_EVENT_ID_LENGTH = 128
MAX_PRODUCER_ID_LENGTH = 128
STORAGE_WARNING_SHARE = 0.8


def parse_timestamp(value: Any) -> Optional[str]:
    """ISO-8601 to a UTC ISO string; naive timestamps are taken as UTC. None when unparseable."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def payload_hash(event: Dict[str, Any]) -> str:
    canonical = json.dumps(
        [event["model_version"], event["prediction_time"], event["features"], event["prediction"], event["producer_id"]],
        sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def storage_usage(database: ProjectDatabase, cap_bytes: int) -> Dict[str, Any]:
    used = database.size_bytes()
    share = used / cap_bytes if cap_bytes else 0.0
    return {"used_bytes": used, "cap_bytes": cap_bytes, "used_share": share, "warning": share >= STORAGE_WARNING_SHARE,
            "full": used >= cap_bytes}


class IngestionService:
    def __init__(self, settings: Settings, catalog: CatalogDatabase):
        self.settings = settings
        self.catalog = catalog

    def validate_event(
        self, raw_event: Any, project: Dict[str, Any], known_versions: Sequence[int]
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        if not isinstance(raw_event, dict):
            return None, "event must be a JSON object"
        event_id = raw_event.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > MAX_EVENT_ID_LENGTH:
            return None, f"event_id must be a non-empty string of at most {MAX_EVENT_ID_LENGTH} characters"
        producer_id = raw_event.get("producer_id")
        if not isinstance(producer_id, str) or not producer_id.strip() or len(producer_id.strip()) > MAX_PRODUCER_ID_LENGTH:
            return None, f"producer_id must be a non-empty string of at most {MAX_PRODUCER_ID_LENGTH} characters"
        model_version = raw_event.get("model_version")
        try:
            model_version = int(model_version)
        except (TypeError, ValueError):
            return None, "model_version must be an integer"
        if model_version not in known_versions:
            return None, f"model_version {model_version} has no baseline in this project"
        prediction_time = parse_timestamp(raw_event.get("prediction_time"))
        if prediction_time is None:
            return None, "prediction_time must be an ISO-8601 timestamp"
        features, problem = validate_event_features(raw_event.get("features"), project["feature_schema"])
        if problem:
            return None, problem
        prediction = raw_event.get("prediction")
        if prediction is None or str(prediction) not in project["label_values"]:
            return None, f"prediction must be one of {project['label_values']}"
        event = {
            "event_id": event_id.strip(), "model_version": model_version, "prediction_time": prediction_time,
            "features": features, "prediction": str(prediction), "producer_id": producer_id.strip(),
        }
        event["payload_hash"] = payload_hash(event)
        return event, None

    def ingest(self, project: Dict[str, Any], database: ProjectDatabase, raw_events: Sequence[Any]) -> Dict[str, Any]:
        """Validate and store a list of events. Returns a per-event report; refuses everything when storage is full."""
        if project["status"] not in ACCEPTING_STATUSES:
            raise ConflictError(f"Project '{project['name']}' is {project['status']} and does not accept events")
        if not raw_events:
            raise RequestValidationError("The request contains no events")
        if len(raw_events) > self.settings.capacity.max_events_per_request:
            raise RequestValidationError(
                f"At most {self.settings.capacity.max_events_per_request} events per request (got {len(raw_events)})"
            )
        usage = storage_usage(database, self.settings.retention.project_storage_cap_bytes)
        if usage["full"]:
            raise StorageFullError(
                f"Project '{project['name']}' reached its storage cap of {self.settings.retention.project_storage_cap_mb} MB; "
                "events are refused until retention cleanup frees space or the cap is raised"
            )

        known_versions = self.catalog.baseline_versions(project["id"])
        valid_events: List[Dict[str, Any]] = []
        rejections: List[Tuple[Optional[str], str]] = []
        rejected_report: List[Dict[str, Any]] = []
        for position, raw_event in enumerate(raw_events):
            event, reason = self.validate_event(raw_event, project, known_versions)
            if event is None:
                event_id = raw_event.get("event_id") if isinstance(raw_event, dict) else None
                event_id = str(event_id)[:MAX_EVENT_ID_LENGTH] if event_id is not None else None
                rejections.append((event_id, reason))
                rejected_report.append({"index": position, "event_id": event_id, "reason": reason})
            else:
                valid_events.append(event)

        stored = database.insert_events(valid_events) if valid_events else {"accepted": [], "duplicates": [], "conflicting": []}
        accepted_ids = set(stored["accepted"])
        accepted_by_producer: Dict[str, int] = {}
        for event in valid_events:
            if event["event_id"] in accepted_ids:
                producer_id = event["producer_id"]
                accepted_by_producer[producer_id] = accepted_by_producer.get(producer_id, 0) + 1
        for producer_id, accepted_count in sorted(accepted_by_producer.items()):
            log.info("Project %s received %d event(s) from producer %s",
                     project["id"], accepted_count, producer_id)
        for event_id in stored["conflicting"]:
            reason = "event_id already stored with different content"
            rejections.append((event_id, reason))
            rejected_report.append({"index": None, "event_id": event_id, "reason": reason})
        database.record_rejections(rejections)
        if rejections:
            log.warning("Project %s: rejected %d of %d event(s); first reason: %s",
                        project["id"], len(rejections), len(raw_events), rejections[0][1])
        return {
            "accepted": len(stored["accepted"]),
            "accepted_by_producer": accepted_by_producer,
            "duplicates": len(stored["duplicates"]),
            "rejected": rejected_report,
            "storage_warning": usage["warning"],
        }
