"""Demo shop API: the app we break on purpose, so the on-call agent can fix it."""

import logging
import time
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, Field

import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("demo-api")

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
DURATION = Histogram("http_request_duration_seconds", "HTTP request time", ["method", "route"])
DB_ERRORS = (psycopg.OperationalError, PoolTimeout)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # wait=False: the app starts even when the database is down. It reports
    # "not ready" until the database answers.
    db.pool.open(wait=False)
    yield
    db.pool.close()


app = FastAPI(title="Demo shop", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def measure(request: Request, call_next):
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # The route pattern, not the raw path, so random URLs can't create
        # endless new metrics.
        route = getattr(request.scope.get("route"), "path", "unknown")
        REQUESTS.labels(request.method, route, status).inc()
        DURATION.labels(request.method, route).observe(time.perf_counter() - start)


async def database_down(request: Request, exc: Exception):
    log.error("database error on %s: %s", request.url.path, exc)
    return JSONResponse({"detail": "database unavailable"}, status_code=503)


for error in DB_ERRORS:
    app.add_exception_handler(error, database_down)


class NewOrder(BaseModel):
    product_id: int = Field(ge=1, le=1000)
    quantity: int = Field(ge=1, le=10)


@app.get("/healthz")
def healthz():
    """Is the process alive? Kubernetes restarts the Pod if not."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    """Can it serve users? Kubernetes sends no traffic until this works."""
    db.check()
    return {"status": "ready"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/products")
def list_products():
    return db.products()


@app.get("/api/orders")
def list_orders():
    return db.orders()


@app.post("/api/orders", status_code=201)
def create_order(order: NewOrder):
    order_id = db.add_order(order.product_id, order.quantity)
    if order_id is None:
        raise HTTPException(404, "no such product")
    log.info("order %s created: product=%s quantity=%s", order_id, order.product_id, order.quantity)
    return {"id": order_id}
