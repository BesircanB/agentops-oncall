import fakeredis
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
    monkeypatch.setattr(intake.jobs, "publish", lambda url, queue, job: out.append(job))
    server = fakeredis.FakeServer()
    monkeypatch.setattr(intake, "store", lambda: fakeredis.FakeRedis(server=server))
    return out


client = TestClient(intake.app)


def test_related_alerts_become_one_job(sent):
    r = client.post("/alerts", json=hook(alert(), alert(pod="api-2")))
    assert r.status_code == 202
    assert len(sent) == 1
    assert sent[0]["alertname"] == "PodCrashLooping"
    assert [a["labels"]["pod"] for a in sent[0]["alerts"]] == ["api-1", "api-2"]


def test_same_incident_keeps_its_id(sent):
    ids = [
        intake.to_job(intake.Webhook(**hook(alert(started=t))))["id"]
        for t in ("2026-12-26T10:00:00Z", "2026-12-26T10:00:00Z", "2026-12-26T12:00:00Z")
    ]
    assert ids[0] == ids[1] != ids[2]


def test_an_open_incident_is_queued_only_once(sent):
    client.post("/alerts", json=hook(alert()))
    again = client.post("/alerts", json=hook(alert(), alert(pod="api-2", started="2026-12-26T09:59:00Z")))
    assert (again.status_code, len(sent)) == (202, 1)


def test_resolved_alerts_are_not_queued(sent):
    assert client.post("/alerts", json=hook(alert("resolved"))).json() == {"queued": None}
    assert sent == []


def test_queue_down_asks_alertmanager_to_retry(sent, monkeypatch):
    def fail(url, queue, job):
        raise pika.exceptions.AMQPConnectionError()

    monkeypatch.setattr(intake.jobs, "publish", fail)
    assert client.post("/alerts", json=hook(alert())).status_code == 503
    # The retry must not be mistaken for a repeat.
    monkeypatch.setattr(intake.jobs, "publish", lambda url, queue, job: sent.append(job))
    client.post("/alerts", json=hook(alert()))
    assert len(sent) == 1
