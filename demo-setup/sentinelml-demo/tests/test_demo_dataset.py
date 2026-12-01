"""Demo dataset preparation (uses the raw Adult files when the repository has them)."""
from pathlib import Path

import pytest
from demo.errors import DataPreparationError

from demo.dataset import FEATURES, POSITIVE_LABEL, TARGET, clean_raw_dataset, create_drifted_pool, load_raw_dataset

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
needs_raw_data = pytest.mark.skipif(not (RAW_DIR / "adult.data").exists(), reason="raw Adult dataset not downloaded")


@pytest.fixture(scope="module")
def cleaned():
    return clean_raw_dataset(load_raw_dataset(RAW_DIR / "adult.test"))


@needs_raw_data
def test_raw_test_file_header_and_label_dots_are_handled(cleaned):
    assert set(cleaned[TARGET]) == {"<=50K", ">50K"}
    assert list(cleaned.columns) == FEATURES + [TARGET] and "?" not in set(cleaned["workclass"])


@needs_raw_data
@pytest.mark.parametrize("drift_type, column, threshold", [("age", "age", 50), ("education", "education-num", 13)])
def test_drifted_pool_over_represents_the_segment(cleaned, drift_type, column, threshold):
    drifted = create_drifted_pool(cleaned, drift_type, 0.0, 3000, seed=1)
    assert (drifted[column] >= threshold).mean() > 2 * (cleaned[column] >= threshold).mean()


@needs_raw_data
def test_concept_shift_raises_the_positive_rate(cleaned):
    plain = create_drifted_pool(cleaned, "age", 0.0, 3000, seed=1)
    shifted = create_drifted_pool(cleaned, "age", 0.8, 3000, seed=1)
    assert (shifted[TARGET] == POSITIVE_LABEL).mean() > (plain[TARGET] == POSITIVE_LABEL).mean() + 0.1


def test_unreadable_dataset_reports_the_file(tmp_path):
    broken = tmp_path / "adult.data"
    broken.write_text("")
    with pytest.raises(DataPreparationError, match="adult.data"):
        load_raw_dataset(broken)
