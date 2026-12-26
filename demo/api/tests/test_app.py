import psycopg
import pytest
from fastapi.testclient import TestClient

import app as api
import db


@pytest.fixture
def client():
    # No "with": the database pool stays closed, so tests need no database.
    return TestClient(api.app)


def fail(*_):
    raise psycopg.OperationalError("connection refused")


def test_alive_even_when_database_is_down(client, monkeypatch):
    monkeypatch.setattr(db, "check", fail)
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 503


def test_ready_when_database_answers(client, monkeypatch):
    monkeypatch.setattr(db, "check", lambda: None)
    assert client.get("/readyz").status_code == 200


def test_create_order(client, monkeypatch):
    monkeypatch.setattr(db, "add_order", lambda product_id, quantity: 7)
    r = client.post("/api/orders", json={"product_id": 1, "quantity": 2})
    assert (r.status_code, r.json()) == (201, {"id": 7})


def test_unknown_product_is_404(client, monkeypatch):
    monkeypatch.setattr(db, "add_order", lambda product_id, quantity: None)
    assert client.post("/api/orders", json={"product_id": 99, "quantity": 1}).status_code == 404


@pytest.mark.parametrize("quantity", [0, 11, "many"])
def test_bad_quantity_is_rejected(client, quantity):
    assert client.post("/api/orders", json={"product_id": 1, "quantity": quantity}).status_code == 422


def test_database_error_hides_details(client, monkeypatch):
    monkeypatch.setattr(db, "products", fail)
    r = client.get("/api/products")
    assert (r.status_code, r.json()) == (503, {"detail": "database unavailable"})


def test_metrics_use_route_patterns(client):
    client.get("/no/such/page")
    body = client.get("/metrics").text
    assert "http_requests_total" in body
    assert "/no/such/page" not in body
