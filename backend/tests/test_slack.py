import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import requests
from fastapi.testclient import TestClient

from conftest import create_project, wait_until
from sentinelml.alerting import Notifier, send_slack_message, validate_slack_webhook
from sentinelml.api import create_app
from sentinelml.errors import DatabaseError, RequestValidationError

URL_A = "https://hooks.slack.com/services/TEAM/CHANNEL/secretA"
URL_B = "https://hooks.slack.com/services/TEAM/CHANNEL/secretB"


def created(client, name):
    response = create_project(client, name=name)
    assert response.status_code == 201
    return response.json()


def stop_worker(platform):
    platform.notifier.stop()
    platform.notifier._stop.clear()


@pytest.mark.parametrize("url", [
    "http://hooks.slack.com/services/a/b/c", "https://hooks.slack.com.evil.test/services/a/b/c",
    "https://hooks.slack.com:443/services/a/b/c", "https://user@hooks.slack.com/services/a/b/c",
    "https://hooks.slack.com/services/a/b/c?x=y", "https://hooks.slack.com/services/a/b/c#fragment",
    "https://hooks.slack.com/services/a/b", "https://hooks.slack.com/services/a/b/c/extra",
    "https://hooks.slack.com/services/a/b/c%2Fsecret", "https://hooks.slack.com/services/a/b/\nc",
])
def test_webhook_rejects_non_slack_or_ambiguous_destinations(url):
    with pytest.raises(RequestValidationError):
        validate_slack_webhook(url)


def test_http_delivery_disables_redirects_and_sanitizes_errors(monkeypatch, caplog):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        raise requests.ConnectionError(f"connection to {url} failed")

    monkeypatch.setattr("sentinelml.alerting.requests.post", post)
    with caplog.at_level(logging.DEBUG):
        assert send_slack_message(URL_A, "hello") == (False, "Network error (ConnectionError)")
    assert calls[0][1] == {"json": {"text": "hello"}, "timeout": 5, "allow_redirects": False}
    assert URL_A not in caplog.text
    monkeypatch.setattr("sentinelml.alerting.requests.post", lambda *args, **kwargs: SimpleNamespace(status_code=302, text=""))
    assert send_slack_message(URL_A, "hello") == (False, "Slack returned HTTP 302")
    monkeypatch.setattr("sentinelml.alerting.requests.post", lambda *args, **kwargs: SimpleNamespace(status_code=200, text="not ok"))
    assert send_slack_message(URL_A, "hello") == (False, "Slack returned an unexpected response")


def test_real_http_payload_without_redirects(monkeypatch):
    seen = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(302 if self.path == "/redirect" else 200)
            self.send_header("Location", "/unexpected")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    original_post = requests.post
    try:
        target = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr("sentinelml.alerting.requests.post",
                            lambda _url, **kwargs: original_post(target + "/ok", **kwargs))
        assert send_slack_message(URL_A, "hello") == (True, None)
        monkeypatch.setattr("sentinelml.alerting.requests.post",
                            lambda _url, **kwargs: original_post(target + "/redirect", **kwargs))
        assert send_slack_message(URL_A, "hello") == (False, "Slack returned HTTP 302")
        assert [path for path, _ in seen] == ["/ok", "/redirect"]
        assert b'"text": "hello"' in seen[0][1]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_project_configuration_is_private_authenticated_and_removed_with_project(client, platform, monkeypatch):
    project = created(client, "Slack project")
    project_id, key = project["project"]["id"], project["api_key"]
    path = f"/api/projects/{project_id}/slack"
    stop_worker(platform)
    with TestClient(create_app(platform.settings, platform=platform)) as anonymous:
        for method, suffix in (("get", ""), ("put", ""), ("delete", ""), ("post", "/test"),
                               ("post", "/deliveries/1/retry")):
            response = getattr(anonymous, method)(path + suffix, headers={"X-API-Key": key})
            assert response.status_code == 401
    assert client.put(path, json={"webhook_url": "https://evil.test"}).status_code == 422
    assert client.put(path, json={"webhook_url": URL_A}).status_code == 204
    secret_path = platform.notifier._path(project_id)
    assert secret_path.read_text() == URL_A and os.stat(secret_path).st_mode & 0o777 == 0o600
    assert URL_A not in client.get(path).text
    assert URL_A not in client.get(f"/api/projects/{project_id}").text
    assert client.put(path, json={"webhook_url": ""}).status_code == 422
    assert secret_path.read_text() == URL_A
    sent = []
    monkeypatch.setattr("sentinelml.alerting.requests.post", lambda url, **kwargs:
                        sent.append((url, kwargs)) or SimpleNamespace(status_code=200, text="ok"))
    assert client.post(path + "/test").status_code == 204
    assert sent[0][0] == URL_A and "Slack project" in sent[0][1]["json"]["text"]
    monkeypatch.setattr("sentinelml.alerting.requests.post",
                        lambda *args, **kwargs: (_ for _ in ()).throw(requests.Timeout(URL_A)))
    response = client.post(path + "/test")
    assert response.status_code == 502 and URL_A not in response.text
    assert client.post(f"/api/projects/{project_id}/archive").status_code == 200
    assert client.delete(f"/api/projects/{project_id}").status_code == 204
    assert not secret_path.exists()


def test_queue_retries_persist_isolate_projects_and_reject_rerouting(client, platform, monkeypatch, caplog):
    first, second = created(client, "First"), created(client, "Second")
    first_id, second_id = first["project"]["id"], second["project"]["id"]
    stop_worker(platform)
    notifier = platform.notifier
    first_db, second_db = platform.databases.get(first_id), platform.databases.get(second_id)
    for project_id, url in ((first_id, URL_A), (second_id, URL_B)):
        assert client.put(f"/api/projects/{project_id}/slack", json={"webhook_url": url}).status_code == 204
    project_a, project_b = platform.project(first_id), platform.project(second_id)
    notifier.alert(first_db, project_a, "alert", "warning", "Warning")
    notifier.alert(first_db, project_a, "alert", "critical", "Suppressed", notify=False)
    notifier.alert(first_db, project_a, "alert", "critical", "Critical A", {"feature": "age"})
    notifier.alert(second_db, project_b, "alert", "critical", "Critical B")
    calls = []

    def fail_a(url, **kwargs):
        calls.append((url, kwargs))
        if url == URL_A:
            raise requests.Timeout(f"timeout for {url}")
        return SimpleNamespace(status_code=200, text="ok")

    monkeypatch.setattr("sentinelml.alerting.requests.post", fail_a)
    for attempt, delay in enumerate((5, 30, 120, 600, 0), 1):
        if attempt > 1:
            first_db.write("UPDATE slack_deliveries SET next_attempt_at='2000-01-01'")
        before = datetime.now(timezone.utc)
        notifier.process_due()
        state = client.get(f"/api/projects/{first_id}/slack").json()
        assert state["deliveries"][0]["attempts"] == attempt
        assert state["deliveries"][0]["status"] == ("failed" if attempt == 5 else "pending")
        if delay:
            row = first_db.read_one("SELECT next_attempt_at FROM slack_deliveries")
            scheduled = datetime.fromisoformat(row["next_attempt_at"])
            assert delay - 1 <= (scheduled - before).total_seconds() <= delay + 2
    assert [url for url, _ in calls].count(URL_B) == 1
    assert "Critical B" in next(kw["json"]["text"] for url, kw in calls if url == URL_B)
    assert client.get(f"/api/projects/{second_id}/slack").json()["deliveries"][0]["status"] == "delivered"
    assert URL_A not in caplog.text and URL_B not in caplog.text

    delivery_id = state["deliveries"][0]["id"]
    assert client.post(f"/api/projects/{first_id}/slack/deliveries/{delivery_id}/retry").status_code == 204
    restarted = Notifier(platform)
    monkeypatch.setattr("sentinelml.alerting.requests.post", lambda *args, **kwargs: SimpleNamespace(status_code=200, text="ok"))
    restarted.start()
    try:
        wait_until(lambda: client.get(f"/api/projects/{first_id}/slack").json()["deliveries"][0]["status"] == "delivered")
    finally:
        restarted.stop()
    state = client.get(f"/api/projects/{first_id}/slack").json()
    assert state["deliveries"][0]["status"] == "delivered" and state["deliveries"][0]["attempts"] == 1

    notifier.alert(first_db, project_a, "alert", "critical", "Old destination")
    old_id = client.get(f"/api/projects/{first_id}/slack").json()["deliveries"][0]["id"]
    assert client.put(f"/api/projects/{first_id}/slack", json={"webhook_url": URL_B}).status_code == 204
    old = client.get(f"/api/projects/{first_id}/slack").json()["deliveries"][0]
    assert old["status"] == "failed" and not old["retryable"]
    assert client.post(f"/api/projects/{first_id}/slack/deliveries/{old_id}/retry").status_code == 409
    assert client.delete(f"/api/projects/{first_id}/slack").status_code == 204
    notifier.alert(first_db, project_a, "alert", "critical", "Dashboard only")
    assert client.get(f"/api/projects/{first_id}/slack").json()["total"] == 2
    assert len(first_db.list_activity()) >= 5


def test_queue_and_activity_are_atomic_and_retention_cascades(client, platform):
    project_id = created(client, "Atomic")["project"]["id"]
    stop_worker(platform)
    database = platform.databases.get(project_id)
    database.write("CREATE TRIGGER reject_delivery BEFORE INSERT ON slack_deliveries BEGIN SELECT RAISE(FAIL, 'test'); END")
    with pytest.raises(DatabaseError):
        database.add_activity("alert", "critical", "Must roll back", slack_destination_hash="hash")
    assert all(row["title"] != "Must roll back" for row in database.list_activity())
    database.write("DROP TRIGGER reject_delivery")
    database.add_activity("alert", "critical", "Expires", slack_destination_hash="hash")
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    database.delete_expired(future, future)
    assert database.slack_delivery_status("hash")["total"] == 0


def test_delivery_pages_reach_older_failures(client, platform):
    project_id = created(client, "Pages")["project"]["id"]
    stop_worker(platform)
    path = f"/api/projects/{project_id}/slack"
    assert client.put(path, json={"webhook_url": URL_A}).status_code == 204
    project = platform.project(project_id)
    database = platform.databases.get(project_id)
    for number in range(21):
        platform.notifier.alert(database, project, "alert", "critical", f"Alert {number}")
    first, second = client.get(path).json(), client.get(path + "?offset=20").json()
    assert first["total"] == 21 and len(first["deliveries"]) == 20
    assert second["deliveries"][0]["title"] == "Alert 0"
