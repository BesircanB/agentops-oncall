"""Alert intake: turns Alertmanager webhooks into incident jobs in RabbitMQ."""

import hashlib
import logging
import os

import pika.exceptions
import redis
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import jobs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("pika").setLevel(logging.WARNING)
log = logging.getLogger("oncall.intake")

MAX_ALERTS = 20  # enough evidence for one incident
OPEN_SECONDS = 30 * 60  # as long as an approval in Telegram stays valid


class Alert(BaseModel):
    status: str
    labels: dict[str, str]
    annotations: dict[str, str] = {}
    startsAt: str


class Webhook(BaseModel):
    groupKey: str
    groupLabels: dict[str, str] = {}
    alerts: list[Alert]


app = FastAPI(title="On-call intake", docs_url=None, redoc_url=None, openapi_url=None)


def to_job(hook: Webhook) -> dict | None:
    """One group of related alerts is one job. None if nothing is firing."""
    firing = [a for a in hook.alerts if a.status == "firing"]
    if not firing:
        return None
    started_at = min(a.startsAt for a in firing)
    return {
        # The same incident always gets the same id, also when it is sent twice.
        "id": hashlib.sha256(f"{hook.groupKey}|{started_at}".encode()).hexdigest()[:12],
        "alertname": hook.groupLabels.get("alertname") or firing[0].labels.get("alertname", "unknown"),
        "namespace": hook.groupLabels.get("namespace") or firing[0].labels.get("namespace", ""),
        "started_at": started_at,
        "alerts": [
            {"labels": a.labels, "summary": a.annotations.get("summary", ""), "started_at": a.startsAt}
            for a in firing[:MAX_ALERTS]
        ],
    }


def store():
    return redis.from_url(os.environ["REDIS_URL"], socket_timeout=3)


def claim(job: dict) -> bool:
    """One broken app raises several alerts, and they repeat. Redis lets only the
    first one through; the others would give you the same diagnosis again."""
    return bool(store().set(f"open:{job['namespace']}", job["id"], nx=True, ex=OPEN_SECONDS))


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/alerts", status_code=202)
def alerts(hook: Webhook):
    job = to_job(hook)
    if job is None:
        return {"queued": None}
    try:
        if not claim(job):
            log.info("skipped %s: %s already has an open incident", job["id"], job["namespace"])
            return {"queued": None}
        try:
            jobs.publish(os.environ["AMQP_URL"], jobs.INCIDENTS, job)
        except Exception:
            store().delete(f"open:{job['namespace']}")  # so that the retry gets through
            raise
    except (pika.exceptions.AMQPError, redis.RedisError, OSError) as e:
        log.error("can't queue %s: %r", job["id"], e)
        # An error answer makes Alertmanager send it again later.
        raise HTTPException(503, "queue unavailable")
    log.info("queued incident %s: %s in %s", job["id"], job["alertname"], job["namespace"])
    return {"queued": job["id"]}
