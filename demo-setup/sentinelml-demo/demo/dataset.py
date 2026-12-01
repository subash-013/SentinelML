"""Demo dataset: the UCI Adult income data, split into model training data, reference data and traffic pools.

The drifted traffic pool over-represents one population segment (covariate shift) and relabels part of
the full-time educated "<=50K" rows as ">50K" (concept shift), so the deployed model genuinely gets worse
and retraining can fix it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
import requests
from demo.errors import DataPreparationError
from demo.settings import Settings

NUMERICAL_FEATURES = ["age", "fnlwgt", "education-num", "capital-gain", "capital-loss", "hours-per-week"]
CATEGORICAL_FEATURES = ["workclass", "education", "marital-status", "occupation", "relationship", "race", "sex",
                        "native-country"]
FEATURES = NUMERICAL_FEATURES + CATEGORICAL_FEATURES
TARGET = "income"
POSITIVE_LABEL = ">50K"
RAW_COLUMNS = [
    "age", "workclass", "fnlwgt", "education", "education-num", "marital-status", "occupation", "relationship",
    "race", "sex", "capital-gain", "capital-loss", "hours-per-week", "native-country", TARGET,
]
WHITE_COLLAR_OCCUPATIONS = {"Exec-managerial", "Prof-specialty", "Tech-support", "Sales", "Adm-clerical"}
UCI_BASE_URL = "https://archive.ics.uci.edu/ml/machine-learning-databases/adult/"
RAW_FILE_NAMES = ("adult.data", "adult.test")
DOWNLOAD_TIMEOUT_SECONDS = 60
MIN_DOWNLOAD_BYTES = 100_000
SPLIT_SEED = 42
TRAIN_SHARE, REFERENCE_SHARE = 0.6, 0.15
DRIFTED_POOL_ROWS = 3000
OVERSAMPLE_WEIGHT = 30.0
log = logging.getLogger("demo.dataset")


@dataclass(frozen=True)
class DemoFiles:
    raw_dir: Path
    train: Path
    reference: Path
    normal_pool: Path
    drifted_pool: Path

    @classmethod
    def from_settings(cls, settings: Settings) -> "DemoFiles":
        demo_dir = settings.demo_dir
        return cls(settings.data_dir / "raw", demo_dir / "train.csv", demo_dir / "reference.csv",
                   demo_dir / "normal_pool.csv", demo_dir / "drifted_pool.csv")

    def all_present(self) -> bool:
        return all(path.exists() for path in (self.train, self.reference, self.normal_pool, self.drifted_pool))


def download_raw_data(raw_dir: Path) -> None:
    """Download adult.data / adult.test from the UCI repository when they are missing."""
    for file_name in RAW_FILE_NAMES:
        file_path = raw_dir / file_name
        if file_path.exists():
            continue
        url = UCI_BASE_URL + file_name
        log.info("Downloading %s", url)
        try:
            response = requests.get(url, timeout=DOWNLOAD_TIMEOUT_SECONDS)
            response.raise_for_status()
        except requests.RequestException as error:
            raise DataPreparationError(
                f"Cannot download {url}: {error}. Check network access, or place the file at {file_path} manually."
            ) from error
        if len(response.content) < MIN_DOWNLOAD_BYTES:
            raise DataPreparationError(f"Downloaded {url} is only {len(response.content)} bytes; not a valid Adult file")
        partial_path = file_path.with_name(file_name + ".part")
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            partial_path.write_bytes(response.content)
            partial_path.replace(file_path)
        except OSError as error:
            raise DataPreparationError(f"Cannot write {file_path}: {error}") from error


def load_raw_dataset(file_path: Path) -> pd.DataFrame:
    """adult.test starts with a junk header line and its labels end with a dot."""
    try:
        dataset = pd.read_csv(
            file_path, names=RAW_COLUMNS, header=None, skipinitialspace=True, comment="|", keep_default_na=False,
            dtype={column: "object" for column in CATEGORICAL_FEATURES + [TARGET]},
        )
    except (OSError, pd.errors.ParserError, pd.errors.EmptyDataError) as error:
        raise DataPreparationError(f"Cannot read dataset file {file_path}: {error}. Delete it to download it again.") from error
    dataset = dataset.dropna(how="all")
    if dataset.empty:
        raise DataPreparationError(f"Dataset file {file_path} contains no rows. Delete it to download it again.")
    dataset[TARGET] = dataset[TARGET].astype(str).str.strip().str.rstrip(".")
    return dataset.reset_index(drop=True)


def clean_raw_dataset(raw_dataset: pd.DataFrame) -> pd.DataFrame:
    """Trim strings, replace '?' by 'Unknown', drop rows without numbers or a valid label."""
    cleaned = raw_dataset[FEATURES + [TARGET]].copy()
    for column in CATEGORICAL_FEATURES + [TARGET]:
        cleaned[column] = cleaned[column].astype(str).str.strip().replace({"?": "Unknown", "": "Unknown"})
    for column in NUMERICAL_FEATURES:
        cleaned[column] = pd.to_numeric(cleaned[column], errors="coerce")
    cleaned = cleaned.dropna(subset=NUMERICAL_FEATURES)
    cleaned[NUMERICAL_FEATURES] = cleaned[NUMERICAL_FEATURES].astype(float)
    return cleaned[cleaned[TARGET].isin(["<=50K", ">50K"])].reset_index(drop=True)


def create_drifted_pool(pool: pd.DataFrame, drift_type: str, concept_shift: float, row_count: int, seed: int) -> pd.DataFrame:
    """Weighted resampling towards one segment (age 50+, degree holders, or white-collar jobs) plus concept shift."""
    if drift_type == "age":
        oversampled = pool["age"] >= 50
    elif drift_type == "education":
        oversampled = pool["education-num"] >= 13
    else:
        oversampled = pool["occupation"].isin(WHITE_COLLAR_OCCUPATIONS)
    sampling_weights = np.where(oversampled, OVERSAMPLE_WEIGHT, 1.0)
    random_generator = np.random.default_rng(seed)
    chosen_rows = random_generator.choice(len(pool), size=min(row_count, len(pool) - 1), replace=False,
                                          p=sampling_weights / sampling_weights.sum())
    drifted = pool.iloc[chosen_rows].reset_index(drop=True)
    if concept_shift > 0:
        relabel_candidates = (drifted["education-num"] >= 10) & (drifted["hours-per-week"] >= 40) & (drifted[TARGET] == "<=50K")
        relabelled = relabel_candidates & (random_generator.random(len(drifted)) < concept_shift)
        drifted.loc[relabelled, TARGET] = POSITIVE_LABEL
    return drifted


def prepare_demo_dataset(settings: Settings) -> Dict[str, int]:
    """Create train/reference/normal/drifted CSV files once; later calls reuse them."""
    files = DemoFiles.from_settings(settings)
    if files.all_present():
        log.info("Demo dataset already prepared in %s", settings.demo_dir)
        return {}
    download_raw_data(files.raw_dir)
    raw_dataset = pd.concat([load_raw_dataset(files.raw_dir / name) for name in RAW_FILE_NAMES], ignore_index=True)
    cleaned = clean_raw_dataset(raw_dataset).sample(frac=1.0, random_state=SPLIT_SEED).reset_index(drop=True)
    train_end = int(len(cleaned) * TRAIN_SHARE)
    reference_end = train_end + int(len(cleaned) * REFERENCE_SHARE)
    normal_pool = cleaned.iloc[reference_end:].reset_index(drop=True)
    outputs = {
        files.train: cleaned.iloc[:train_end],
        files.reference: cleaned.iloc[train_end:reference_end],
        files.normal_pool: normal_pool,
        files.drifted_pool: create_drifted_pool(normal_pool, settings.demo.drift_type, settings.demo.concept_shift,
                                                DRIFTED_POOL_ROWS, SPLIT_SEED),
    }
    for output_path, frame in outputs.items():
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            frame.to_csv(output_path, index=False)
        except OSError as error:
            raise DataPreparationError(f"Cannot write demo dataset file {output_path}: {error}") from error
    sizes = {path.stem: len(frame) for path, frame in outputs.items()}
    log.info("Prepared demo dataset: %s", sizes)
    return sizes
