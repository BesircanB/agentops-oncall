"""Needs a real RabbitMQ: set TEST_AMQP_URL (CI does), otherwise skipped."""

import os

import pytest

import jobs

URL = os.environ.get("TEST_AMQP_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_AMQP_URL is not set")


@pytest.fixture
def connection(monkeypatch):
    # Own queue names, so a test can never touch real incidents.
    monkeypatch.setattr(jobs, "QUEUE", "test")
    monkeypatch.setattr(jobs, "DEAD", "test.dead")
    c = jobs.connect(URL)
    yield c
    ch = c.channel()
    ch.queue_delete("test")
    ch.queue_delete("test.dead")
    c.close()


def waiting(connection, queue):
    return connection.channel().queue_declare(queue, passive=True).method.message_count


def test_job_is_delivered_and_removed(connection):
    jobs.publish(URL, {"id": "a"})
    seen = []
    jobs.work(connection, seen.append, limit=1)
    assert seen == [{"id": "a"}]
    assert waiting(connection, "test") == 0


def test_job_moves_to_dead_letter_queue_after_three_attempts(connection):
    jobs.publish(URL, {"id": "bad"})
    seen = []

    def fail(job):
        seen.append(job["id"])
        raise RuntimeError("no luck")

    jobs.work(connection, fail, retry_delay=0, limit=3)
    connection.sleep(1)  # dead-lettering happens in the background
    assert seen == ["bad"] * 3
    assert waiting(connection, "test") == 0
    assert waiting(connection, "test.dead") == 1
