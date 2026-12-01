"""Project feature schema: inference from reference data, typed DataFrames and event feature validation."""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import pandas as pd

NUMERICAL, CATEGORICAL = "numerical", "categorical"
FEATURE_TYPES = (NUMERICAL, CATEGORICAL)
MISSING_CATEGORY = "<missing>"
MAX_FEATURES = 200


def infer_feature_schema(
    frame: pd.DataFrame, excluded_columns: Iterable[str], type_overrides: Mapping[str, str]
) -> Tuple[List[Dict[str, str]], List[str]]:
    """One entry per feature column: numeric dtypes become numerical, everything else categorical.

    `type_overrides` maps a column to "numerical" or "categorical" to correct the inference.
    """
    problems: List[str] = []
    excluded = set(excluded_columns)
    feature_columns = [column for column in frame.columns if column not in excluded]
    unknown_overrides = sorted(set(type_overrides) - set(feature_columns))
    if unknown_overrides:
        problems.append(f"Type overrides name unknown feature column(s): {', '.join(unknown_overrides)}")
    if not feature_columns:
        problems.append("Reference data has no feature columns besides the label/prediction columns")
    if len(feature_columns) > MAX_FEATURES:
        problems.append(f"Reference data has {len(feature_columns)} feature columns; at most {MAX_FEATURES} are supported")
    schema: List[Dict[str, str]] = []
    for column in feature_columns:
        requested_type = type_overrides.get(column)
        if requested_type is not None and requested_type not in FEATURE_TYPES:
            problems.append(f"Type override for '{column}' must be numerical or categorical, not '{requested_type}'")
            requested_type = None
        feature_type = requested_type or (NUMERICAL if pd.api.types.is_numeric_dtype(frame[column]) else CATEGORICAL)
        if feature_type == NUMERICAL:
            numeric_values = pd.to_numeric(frame[column], errors="coerce")
            if numeric_values.notna().sum() == 0:
                problems.append(f"Numerical feature '{column}' has no numeric values in the reference data")
        schema.append({"name": str(column), "type": feature_type})
    return schema, problems


def coerce_frame(frame: pd.DataFrame, schema: Sequence[Mapping[str, str]]) -> pd.DataFrame:
    """Typed copy with exactly the schema columns: numerical -> float (NaN when missing), categorical -> str."""
    typed = pd.DataFrame(index=frame.index)
    for feature in schema:
        column = frame[feature["name"]]
        if feature["type"] == NUMERICAL:
            typed[feature["name"]] = pd.to_numeric(column, errors="coerce").astype(float)
        else:
            typed[feature["name"]] = column.where(column.notna(), MISSING_CATEGORY).astype(str)
    return typed


def frame_from_feature_rows(rows: Sequence[Mapping[str, Any]], schema: Sequence[Mapping[str, str]]) -> pd.DataFrame:
    names = [feature["name"] for feature in schema]
    return coerce_frame(pd.DataFrame([{name: row.get(name) for name in names} for row in rows], columns=names), schema)


def validate_event_features(
    features: Any, schema: Sequence[Mapping[str, str]]
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Return (clean features, None) or (None, reason). Extra keys are ignored; null means missing."""
    if not isinstance(features, dict):
        return None, "features must be a JSON object"
    clean: Dict[str, Any] = {}
    for feature in schema:
        name = feature["name"]
        if name not in features:
            return None, f"missing feature '{name}'"
        value = features[name]
        if value is None:
            clean[name] = None
        elif feature["type"] == NUMERICAL:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                return None, f"feature '{name}' must be a finite number or null"
            clean[name] = value
        else:
            if not isinstance(value, (str, int, float, bool)):
                return None, f"feature '{name}' must be a string, number or null"
            clean[name] = str(value)
    return clean, None
