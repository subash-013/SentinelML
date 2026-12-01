"""Label uploads (flow 5.4, rule R5): parse CSV or JSON rows and match them to stored events."""
from __future__ import annotations

import csv
import io
from typing import Any, Dict, List, Sequence, Tuple

from sentinelml.errors import RequestValidationError

EVENT_ID_COLUMN = "event_id"
LABEL_COLUMN_NAMES = ("correct_label", "label")
MAX_LABEL_ROWS = 100_000


def parse_label_csv(content: bytes) -> List[Tuple[str, str]]:
    """Rows of (event_id, label) from a CSV with an event_id column and a correct_label (or label) column."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise RequestValidationError(f"The label file is not UTF-8 text: {error}") from error
    reader = csv.DictReader(io.StringIO(text))
    columns = [column.strip() for column in (reader.fieldnames or [])]
    label_column = next((name for name in LABEL_COLUMN_NAMES if name in columns), None)
    if EVENT_ID_COLUMN not in columns or label_column is None:
        raise RequestValidationError("The label file needs the columns event_id and correct_label")
    rows: List[Tuple[str, str]] = []
    for row in reader:
        normalised = {(key or "").strip(): (value or "").strip() for key, value in row.items()}
        rows.append((normalised[EVENT_ID_COLUMN], normalised[label_column]))
        if len(rows) > MAX_LABEL_ROWS:
            raise RequestValidationError(f"At most {MAX_LABEL_ROWS} labels per upload")
    if not rows:
        raise RequestValidationError("The label file has no rows")
    return rows


def parse_label_json(entries: Any) -> List[Tuple[str, str]]:
    if not isinstance(entries, list) or not entries:
        raise RequestValidationError("'labels' must be a non-empty list of {event_id, label} objects")
    if len(entries) > MAX_LABEL_ROWS:
        raise RequestValidationError(f"At most {MAX_LABEL_ROWS} labels per upload")
    rows: List[Tuple[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise RequestValidationError("Every label entry must be an object with event_id and label")
        label = entry.get("label", entry.get("correct_label"))
        rows.append((str(entry.get("event_id", "")).strip(), "" if label is None else str(label).strip()))
    return rows


def split_by_label_validity(
    rows: Sequence[Tuple[str, str]], label_values: Sequence[str]
) -> Tuple[List[Tuple[str, str]], List[Dict[str, Any]]]:
    """Separate rows whose event_id is empty or whose label is not one of the project's labels."""
    allowed = set(label_values)
    valid: List[Tuple[str, str]] = []
    invalid: List[Dict[str, Any]] = []
    for event_id, label in rows:
        if not event_id:
            invalid.append({"event_id": event_id, "label": label, "problem": "empty event_id"})
        elif label not in allowed:
            invalid.append({"event_id": event_id, "label": label, "problem": f"label must be one of {sorted(allowed)}"})
        else:
            valid.append((event_id, label))
    return valid, invalid
