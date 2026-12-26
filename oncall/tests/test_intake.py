import pika.exceptions
import pytest
from fastapi.testclient import TestClient

import intake


def alert(status="firing", started="2026-12-26T10:00:00Z", pod="api-1"):
    return {
        "status": status,
        "labels": {"alertname": "PodCrashLooping", "namespace": "demo", "pod": pod},
        "annotations": {"summary": f"{pod} keeps crashing"},
        "startsAt": started,
    }


def hook(*alerts):
    return {"groupKey": "g1", "groupLabels": {"alertname": "PodCrashLooping", "namespace": "demo"}, "alerts": list(alerts)}


@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setenv("AMQP_URL", "amqp://test")
    out = []
    monkeypatch.setattr(intake.jobs, "publish", lambda url, job: out.append(job))
    return out


client = TestClient(intake.app)


def test_related_alerts_become_one_job(sent):
    r = client.post("/alerts", json=hook(alert(), alert(pod="api-2")))
    assert r.status_code == 202
    assert len(sent) == 1
    assert sent[0]["alertname"] == "PodCrashLooping"
    assert [a["labels"]["pod"] for a in sent[0]["alerts"]] == ["api-1", "api-2"]


def test_same_incident_keeps_its_id(sent):
    client.post("/alerts", json=hook(alert()))
    client.post("/alerts", json=hook(alert()))
    client.post("/alerts", json=hook(alert(started="2026-12-26T12:00:00Z")))
    assert sent[0]["id"] == sent[1]["id"] != sent[2]["id"]


def test_resolved_alerts_are_not_queued(sent):
    assert client.post("/alerts", json=hook(alert("resolved"))).json() == {"queued": None}
    assert sent == []


def test_queue_down_asks_alertmanager_to_retry(sent, monkeypatch):
    def fail(url, job):
        raise pika.exceptions.AMQPConnectionError()

    monkeypatch.setattr(intake.jobs, "publish", fail)
    assert client.post("/alerts", json=hook(alert())).status_code == 503
