from demo.model_service import LoadedModel, ModelService, PredictionRequest
from demo.settings import load_settings
from demo.dataset import FEATURES


class PredictionModel:
    def predict(self, frame):
        return ["<=50K"]


class EventRecorder:
    def __init__(self):
        self.events = []

    def enqueue(self, event):
        self.events.append(event)


def test_gateway_returns_and_forwards_unique_producer_ids(monkeypatch):
    monkeypatch.setenv("DEMO_CONTROL_TOKEN", "test-token")
    settings = load_settings()
    gateway = ModelService(settings)
    gateway.model = LoadedModel(1, PredictionModel())
    gateway.sender = EventRecorder()
    request = PredictionRequest(features={
        feature: (40 if feature in ("age", "fnlwgt", "education-num", "capital-gain", "capital-loss", "hours-per-week")
                  else "demo")
        for feature in FEATURES
    })

    first = gateway.predict(request)
    second = gateway.predict(request)

    expected = list(settings.demo.producer_ids[:2])
    assert [first["producer_id"], second["producer_id"]] == expected
    assert [event["producer_id"] for event in gateway.sender.events] == expected
    assert len(set(expected)) == 2
