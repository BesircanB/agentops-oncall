import asyncio
import os

import fakeredis
import httpx2
import pytest
import redis.exceptions
from fastapi.testclient import TestClient

os.environ |= {"MODELS": "main/model,backup/model", "REDIS_URL": "redis://unused", "OPENROUTER_API_KEY": "test-key"}
import app as gateway  # noqa: E402
from budget import Budget, Refused  # noqa: E402
from redact import redact  # noqa: E402

HEADERS = {"x-app": "oncall"}
OK = {"choices": [{"message": {"role": "assistant", "content": "hi"}}], "usage": {"cost": 0.001}}


@pytest.fixture
def setup(monkeypatch):
    """A gateway with a fake Redis and a fake OpenRouter that answers from `answers`."""
    sent, answers = [], []

    def openrouter(request):
        import json

        sent.append(json.loads(request.content))
        status, body = answers.pop(0) if answers else (200, OK)
        return httpx2.Response(status, json=body)

    monkeypatch.setattr(gateway, "http", httpx2.AsyncClient(transport=httpx2.MockTransport(openrouter)))
    monkeypatch.setattr(gateway, "budget", Budget(fakeredis.FakeAsyncRedis(), 1.0, 5))
    with TestClient(gateway.app) as client:
        yield client, sent, answers


def ask(client, text="hello", **extra):
    return client.post("/v1/chat/completions", headers=HEADERS, json={"messages": [{"role": "user", "content": text}], **extra})


def test_secrets_never_reach_the_model(setup):
    client, sent, _ = setup
    ask(client, "failed: postgresql://demo:s3cretpass@postgres:5432/demo")
    assert "s3cretpass" not in str(sent)
    assert "postgresql://demo:[REDACTED]@postgres:5432/demo" in str(sent)


def test_only_providers_without_storage_are_allowed(setup):
    client, sent, _ = setup
    ask(client)
    assert sent[0]["provider"]["zdr"] is True
    assert sent[0]["provider"]["data_collection"] == "deny"


def test_backup_model_answers_when_the_first_fails(setup):
    client, sent, answers = setup
    answers.append((503, {"error": "down"}))
    assert ask(client).json()["model"] == "backup/model"
    assert [s["model"] for s in sent] == ["main/model", "backup/model"]


def test_real_cost_is_counted(setup):
    client, _, _ = setup
    ask(client)
    ask(client)
    assert client.get("/spend/oncall").json()["spent_usd"] == pytest.approx(0.002)


def test_budget_cap_stops_calls(setup, monkeypatch):
    client, sent, _ = setup
    monkeypatch.setattr(gateway.budget, "cap", 1000)  # a tenth of a cent
    assert ask(client).status_code == 429
    assert sent == []


def test_rate_limit(setup):
    client, _, _ = setup
    assert [ask(client).status_code for _ in range(6)] == [200] * 5 + [429]


def test_no_redis_means_no_call(setup, monkeypatch):
    client, sent, _ = setup

    async def broken(app):
        raise redis.exceptions.ConnectionError()

    monkeypatch.setattr(gateway.budget, "check_rate", broken)
    assert ask(client).status_code == 503
    assert sent == []


def test_unknown_apps_and_models_are_refused(setup):
    client, sent, _ = setup
    assert ask(client, model="expensive/model").status_code == 400
    assert client.post("/v1/chat/completions", headers={"x-app": "x"}, json={"messages": [{}]}).status_code == 403
    assert sent == []


def test_many_calls_at_once_cannot_pass_the_cap():
    async def run():
        budget = Budget(fakeredis.FakeAsyncRedis(), 1.0, 100)
        results = await asyncio.gather(*(budget.reserve("a", 0.3) for _ in range(10)), return_exceptions=True)
        return sum(not isinstance(r, Refused) for r in results), await budget.spent("a")

    assert asyncio.run(run()) == (3, pytest.approx(0.9))


@pytest.mark.parametrize(
    "secret",
    [
        "sk-or-v1-0123456789abcdef0123",
        "ghp_0123456789abcdefghijABCDEFGHIJ012345",
        "123456789:AAabcdefghijklmnopqrstuvwxyz0123456",
        "0123456789abcdef" * 3,
        "eyJhbGciOi.eyJzdWIiOi.abc123",
    ],
)
def test_known_secret_formats(secret):
    assert secret not in redact(f"value {secret} end")


def test_passwords_in_text_and_json():
    assert "hunter22" not in redact('password=hunter22 {"api_key": "hunter22"} {\\"token\\": \\"hunter22\\"}')


@pytest.mark.parametrize("text", ["ERROR: DATABASE_URL is not set", "image sha256:" + "ab" * 32, "revision 2 of api:0.1.0", "http://api:8000/readyz"])
def test_useful_text_stays(text):
    assert redact(text) == text
