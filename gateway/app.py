"""LLM gateway: the only place that holds the OpenRouter key.

Every model call of our apps goes through here. The gateway checks the rate
limit and budget, removes secrets, allows only providers that don't store
data, and tries a second model when the first one fails.
"""

import json
import logging
import os
import time

import httpx2
import redis.asyncio
import redis.exceptions
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from budget import Budget, Refused
from redact import redact_messages

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)
log = logging.getLogger("gateway")

URL = "https://openrouter.ai/api/v1/chat/completions"
MODELS = [m.strip() for m in os.environ["MODELS"].split(",")]  # first choice, then fallback
APPS = {"oncall"}
MAX_INPUT_CHARS = 300_000
MAX_OUTPUT_TOKENS = 4_000
MAX_PRICE = {"prompt": 0.30, "completion": 1.50}  # dollars per million tokens
# The most one call can cost: at least 2 characters per token, at the top price.
MAX_CALL_USD = (MAX_INPUT_CHARS / 2 * MAX_PRICE["prompt"] + MAX_OUTPUT_TOKENS * MAX_PRICE["completion"]) / 1e6

budget = Budget(
    redis.asyncio.from_url(os.environ["REDIS_URL"], socket_timeout=3, socket_connect_timeout=3),
    monthly_usd=float(os.environ.get("MONTHLY_BUDGET_USD", "2")),
    per_minute=int(os.environ.get("CALLS_PER_MINUTE", "30")),
)
http = httpx2.AsyncClient(timeout=httpx2.Timeout(90, connect=10))
app = FastAPI(title="LLM gateway", docs_url=None, redoc_url=None, openapi_url=None)


class ChatRequest(BaseModel):
    """The part of the OpenAI chat format we use. The caller can't choose providers."""

    messages: list[dict] = Field(min_length=1, max_length=200)
    tools: list[dict] = []
    tool_choice: str | dict | None = None
    max_tokens: int = Field(2_000, ge=1, le=MAX_OUTPUT_TOKENS)
    model: str | None = None  # must be one of MODELS; used to compare them


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/v1/chat/completions")
async def chat(request: ChatRequest, x_app: str = Header()):
    if x_app not in APPS:
        raise HTTPException(403, "unknown app")
    if request.model and request.model not in MODELS:
        raise HTTPException(400, f"model must be one of {MODELS}")

    messages = redact_messages(request.messages)
    if len(json.dumps([messages, request.tools])) > MAX_INPUT_CHARS:
        raise HTTPException(413, "the conversation is too long")

    try:
        await budget.check_rate(x_app)
        for model in [request.model] if request.model else MODELS:
            answer = await call(x_app, model, request, messages)
            if answer:
                return answer
            messages = without_reasoning(messages)  # one model can't read another's notes
    except Refused as e:
        raise HTTPException(429, str(e))
    except redis.exceptions.RedisError as e:
        # No counter, no call: otherwise a broken Redis means unlimited spending.
        log.error("redis: %r", e)
        raise HTTPException(503, "budget counter unavailable")
    raise HTTPException(502, "no model answered")


async def call(app_name: str, model: str, request: ChatRequest, messages: list) -> dict | None:
    """One try with one model. None means: try the next model."""
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": request.max_tokens,
        "temperature": 0,
        "provider": {"zdr": True, "data_collection": "deny", "require_parameters": True, "max_price": MAX_PRICE},
    }
    if request.tools:
        body |= {"tools": request.tools, "tool_choice": request.tool_choice or "auto"}

    booking = await budget.reserve(app_name, MAX_CALL_USD)
    started, cost, status = time.monotonic(), 0.0, "error"
    try:
        r = await http.post(URL, json=body, headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"})
        status = str(r.status_code)
        answer = r.json() if r.status_code == 200 else {}
        if not answer.get("choices"):
            log.warning("%s failed: %s %s", model, status, r.text[:300])
            return None
        # No price in the answer? Keep the full booking, never count it as free.
        cost = answer.get("usage", {}).get("cost", MAX_CALL_USD)
        return {"model": model, "choices": answer["choices"], "usage": answer.get("usage", {}) | {"cost": cost}}
    except httpx2.TimeoutException:
        cost = MAX_CALL_USD  # it may still be running and charged
        status = "timeout"
        return None
    except (httpx2.HTTPError, json.JSONDecodeError) as e:
        status = type(e).__name__
        return None
    finally:
        await budget.settle(booking, cost)
        log.info("app=%s model=%s status=%s cost=$%.6f time=%.1fs", app_name, model, status, cost, time.monotonic() - started)


def without_reasoning(messages: list) -> list:
    return [{k: v for k, v in m.items() if not k.startswith("reasoning")} for m in messages]


@app.get("/spend/{app_name}")
async def spend(app_name: str):
    return {"app": app_name, "spent_usd": await budget.spent(app_name), "cap_usd": budget.cap / 1e6}
