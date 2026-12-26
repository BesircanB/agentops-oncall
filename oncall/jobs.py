"""The job queues in RabbitMQ.

    incidents   alerts, for the on-call agent
    diagnoses   results of the agent, for the Telegram bot

Each has a second queue, such as incidents.dead, for jobs that failed 3 times.
"""

import json
import logging
import threading

import pika

log = logging.getLogger("oncall.jobs")

INCIDENTS = "incidents"
DIAGNOSES = "diagnoses"
MAX_ATTEMPTS = 3


def connect(url: str) -> pika.BlockingConnection:
    params = pika.URLParameters(url)
    params.socket_timeout = params.blocked_connection_timeout = 5
    return pika.BlockingConnection(params)


def declare(channel, queue: str) -> None:
    """Create the queue and its dead-letter queue. Does nothing if they exist."""
    channel.queue_declare(f"{queue}.dead", durable=True, arguments={"x-queue-type": "quorum"})
    channel.queue_declare(
        queue,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": "",  # the default exchange routes by queue name
            "x-dead-letter-routing-key": f"{queue}.dead",
        },
    )


def publish(url: str, queue: str, job: dict) -> None:
    """Returns only after RabbitMQ has stored the job; raises if it can't."""
    connection = connect(url)
    try:
        channel = connection.channel()
        declare(channel, queue)
        channel.confirm_delivery()
        _send(channel, queue, json.dumps(job).encode(), attempt=1)
    finally:
        connection.close()


def _send(channel, queue: str, body: bytes, attempt: int) -> None:
    channel.basic_publish(
        "",
        queue,
        body,
        pika.BasicProperties(
            content_type="application/json",
            delivery_mode=pika.DeliveryMode.Persistent,
            headers={"attempt": attempt},
        ),
        mandatory=True,
    )


def work(connection, queue: str, handler, retry_delay: float = 10, limit: int | None = None) -> None:
    """Handle jobs one at a time, forever (or `limit` deliveries, for tests).

    A job is removed only after handler(job) returns. If it raises, the job is
    tried again, and after MAX_ATTEMPTS it moves to the dead-letter queue. If
    this process dies halfway, RabbitMQ gives the job to the next worker.
    """
    channel = connection.channel()
    declare(channel, queue)
    channel.confirm_delivery()
    channel.basic_qos(prefetch_count=1)
    done = 0
    for method, properties, body in channel.consume(queue):
        attempt = (properties.headers or {}).get("attempt", 1)
        error = _run(connection, handler, body)
        if error is None:
            channel.basic_ack(method.delivery_tag)
        elif attempt >= MAX_ATTEMPTS:
            log.error("job failed %s times, moving it to %s.dead: %r", attempt, queue, error)
            channel.basic_reject(method.delivery_tag, requeue=False)
        else:
            log.warning("job failed (attempt %s), trying again: %r", attempt, error)
            connection.sleep(retry_delay)
            _send(channel, queue, body, attempt + 1)  # stored first, so it can't get lost
            channel.basic_ack(method.delivery_tag)
        done += 1
        if done == limit:
            break
    channel.cancel()


def _run(connection, handler, body: bytes) -> Exception | None:
    """Run the handler in a thread, so RabbitMQ heartbeats continue meanwhile."""
    result: list[Exception] = []

    def target():
        try:
            handler(json.loads(body))
        except Exception as e:
            result.append(e)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    while thread.is_alive():
        connection.process_data_events(time_limit=0.2)
    return result[0] if result else None
