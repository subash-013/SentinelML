"""Training script of the Adult income demo project (uploaded to SentinelML as the project's train.py).

SentinelML runs train(training_data, target_column, parameters) in its sandbox when retraining.
`training_data` holds the feature columns, the label column and `sentinel_source`: "reference" for rows of the
current baseline and "recent" for labelled production rows. Recent rows get a higher sample weight so the
model adapts to the new situation. The same function trains version 1 in the demo setup.
"""
from __future__ import annotations

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

NUMERICAL_FEATURES = ["age", "fnlwgt", "education-num", "capital-gain", "capital-loss", "hours-per-week"]
CATEGORICAL_FEATURES = ["workclass", "education", "marital-status", "occupation", "relationship", "race", "sex",
                        "native-country"]
SOURCE_COLUMN = "sentinel_source"


def build_pipeline(parameters):
    preprocessor = ColumnTransformer([
        ("numerical", StandardScaler(), NUMERICAL_FEATURES),
        ("categorical", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
    ])
    classifier = RandomForestClassifier(
        n_estimators=int(parameters.get("n_estimators", 100)),
        max_depth=int(parameters.get("max_depth", 12)),
        random_state=int(parameters.get("random_state", 42)),
        n_jobs=int(parameters.get("n_jobs", 2)),
    )
    return Pipeline([("preprocess", preprocessor), ("model", classifier)])


def train(training_data, target_column, parameters):
    recent_row_weight = float(parameters.get("recent_row_weight", 10.0))
    if SOURCE_COLUMN in training_data.columns:
        sample_weights = np.where(training_data[SOURCE_COLUMN] == "recent", recent_row_weight, 1.0)
    else:
        sample_weights = np.ones(len(training_data))
    pipeline = build_pipeline(parameters)
    pipeline.fit(training_data[NUMERICAL_FEATURES + CATEGORICAL_FEATURES], training_data[target_column].astype(str),
                 model__sample_weight=sample_weights)
    return pipeline
