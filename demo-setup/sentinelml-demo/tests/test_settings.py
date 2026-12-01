import pytest

from demo.settings import load_settings


def test_control_token_is_required(monkeypatch):
    monkeypatch.delenv("DEMO_CONTROL_TOKEN", raising=False)
    with pytest.raises(ValueError, match="DEMO_CONTROL_TOKEN"):
        load_settings()


@pytest.mark.parametrize("name,value", [
    ("DEMO_REQUESTS_PER_SECOND", "0"),
    ("DEMO_CONCEPT_SHIFT", "1.1"),
    ("DEMO_DRIFT_TYPE", "invalid"),
])
def test_invalid_traffic_configuration_is_refused(monkeypatch, name, value):
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-token")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        load_settings()


@pytest.mark.parametrize("producer_ids", [
    "duplicate,duplicate",
    "one",
    "invalid id,server-b",
])
def test_duplicate_or_invalid_gateway_producer_ids_are_refused(monkeypatch, producer_ids):
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-token")
    monkeypatch.setenv("DEMO_PRODUCER_IDS", producer_ids)
    with pytest.raises(ValueError, match="DEMO_PRODUCER_IDS"):
        load_settings()
