"""Prepare files for manual project creation, without calling SentinelML."""
from __future__ import annotations

import json
import logging
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import sklearn
from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

from demo.dataset import FEATURES, POSITIVE_LABEL, TARGET, DemoFiles, prepare_demo_dataset
from demo.settings import Settings
from demo.train_income_model import train

log = logging.getLogger("demo.setup")
TRAINING_SCRIPT = Path(__file__).with_name("train_income_model.py")
TRAINING_PARAMETERS = {"n_estimators": 100, "max_depth": 12, "random_state": 42, "recent_row_weight": 10, "n_jobs": 2}
TRUSTED_MODEL_TYPES = ["sklearn.tree._tree.Tree"]


def run_demo_setup(settings: Settings) -> None:
    import mlflow.sklearn

    prepare_demo_dataset(settings)
    files = DemoFiles.from_settings(settings)
    output = settings.output_dir
    output.mkdir(parents=True, exist_ok=True)
    names = ("reference.csv", "model.zip", "train.py", "requirements.txt", "project-details.txt")
    existing = [name for name in names if (output / name).exists()]
    if existing:
        raise FileExistsError(f"Upload files already exist in {output}: {', '.join(existing)}. Move them before preparing a new set.")
    training = pd.read_csv(files.train)
    validation = training.sample(frac=0.2, random_state=7)
    pipeline = train(training.drop(validation.index), TARGET, TRAINING_PARAMETERS)
    labels = validation[TARGET].tolist()
    predictions = pipeline.predict(validation[FEATURES]).tolist()
    metrics = {
        "accuracy": float(accuracy_score(labels, predictions)),
        "precision": float(precision_score(labels, predictions, pos_label=POSITIVE_LABEL, zero_division=0)),
        "recall": float(recall_score(labels, predictions, pos_label=POSITIVE_LABEL, zero_division=0)),
        "f1": float(f1_score(labels, predictions, pos_label=POSITIVE_LABEL, zero_division=0)),
    }
    with tempfile.TemporaryDirectory(prefix="demo-model-") as directory:
        model = Path(directory) / "model"
        mlflow.sklearn.save_model(pipeline, str(model), skops_trusted_types=TRUSTED_MODEL_TYPES)
        shutil.make_archive(str(output / "model"), "zip", root_dir=model)
    shutil.copyfile(files.reference, output / "reference.csv")
    shutil.copyfile(TRAINING_SCRIPT, output / "train.py")
    (output / "requirements.txt").write_text(f"scikit-learn=={sklearn.__version__}\npandas=={pd.__version__}\n")
    (output / "project-details.txt").write_text(
        "Create a project manually in SentinelML:\n"
        f"Name: {settings.demo.project_name}\nLabel column: {TARGET}\nPrimary metric: accuracy\n"
        f"Positive label: {POSITIVE_LABEL}\nBatch size: {settings.demo.batch_size}\n"
        "Enable automatic retraining, and upload reference.csv, model.zip, train.py and requirements.txt.\n"
        f"Training parameters (Advanced JSON): {json.dumps(TRAINING_PARAMETERS)}\n"
        f"User-provided metrics (Advanced JSON): {json.dumps(metrics)}\n"
        "After creation, copy the project ID, one-time API key, and MLflow model name to demo.env.\n",
        encoding="utf-8",
    )
    log.info("Manual upload files prepared in %s", output)
