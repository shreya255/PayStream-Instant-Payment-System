"""Where published events go.

memory  delivers each event straight to PayStream's consumers, in process. For one API
        process: development, tests and the default Docker setup.
kafka   produces to Apache Kafka with an idempotent producer (acks=all), keyed by
        payment, so one payment's events stay in order on one partition. Consumers run
        in their own process: python -m app.events.kafka_worker

Either way delivery is at-least-once: an event can arrive twice (a publish whose
acknowledgement was lost is sent again), and every consumer ignores events it has
already processed. Payments never wait on the bus: money moves in the database, and
events are only told about it afterwards, through the outbox.
"""

import functools
import logging
from dataclasses import dataclass
from typing import Protocol

from app.config import settings
from app.events.schemas import TOPICS, dead_letter_topic

log = logging.getLogger("paystream.events")


@dataclass(frozen=True)
class Outgoing:
    event_id: str
    topic: str
    key: str
    payload: str
    correlation_id: str | None


class EventBus(Protocol):
    name: str

    def publish(self, batch: list[Outgoing]) -> tuple[set[str], dict[str, str]]:
        """Returns (event ids delivered, {event id: error} for the rest)."""

    def dead_letter(self, topic: str, payload: str, error: str) -> None:
        """Best effort: also put a failed event on the topic's dead-letter queue."""


class InMemoryBus:
    name = "memory"

    def publish(self, batch: list[Outgoing]) -> tuple[set[str], dict[str, str]]:
        from app.events.consumers import dispatch

        for item in batch:
            # Consumer failures are handled (retried, then dead-lettered) inside dispatch,
            # so handing the event over always counts as delivered.
            dispatch(item.topic, item.payload)
        return {item.event_id for item in batch}, {}

    def dead_letter(self, topic: str, payload: str, error: str) -> None:
        pass  # the dead_letters table is the queue


class KafkaBus:
    name = "kafka"

    def __init__(
        self,
        bootstrap_servers: str | None = None,
        flush_seconds: float = 10,
        create_topics: bool = True,
    ) -> None:
        """create_topics=False skips creating topics, for brokers that create them on
        first use (librdkafka's mock cluster in tests) or that forbid it."""
        from confluent_kafka import Producer

        self.bootstrap = bootstrap_servers or settings.kafka_bootstrap_servers
        self.flush_seconds = flush_seconds
        self.producer = Producer(
            {
                "bootstrap.servers": self.bootstrap,
                "client.id": "paystream-outbox",
                "enable.idempotence": True,  # no duplicates from the producer's own retries
                "acks": "all",
                "linger.ms": 5,
                "message.timeout.ms": int(flush_seconds * 1000),
            }
        )
        self._topics_ready = not create_topics

    def ensure_topics(self, timeout: float = 10) -> None:
        """Creates PayStream's topics and their dead-letter queues if they are missing."""
        from confluent_kafka import KafkaException
        from confluent_kafka.admin import AdminClient, NewTopic

        admin = AdminClient({"bootstrap.servers": self.bootstrap})
        names = [*TOPICS, *(dead_letter_topic(t) for t in TOPICS)]
        futures = admin.create_topics(
            [NewTopic(n, num_partitions=3, replication_factor=1) for n in names],
            operation_timeout=timeout,
            request_timeout=timeout,
        )
        for future in futures.values():
            try:
                future.result(timeout=timeout)
            except KafkaException as exc:
                if "TOPIC_ALREADY_EXISTS" not in str(exc):
                    raise
        self._topics_ready = True

    def publish(self, batch: list[Outgoing]) -> tuple[set[str], dict[str, str]]:
        delivered: set[str] = set()
        errors: dict[str, str] = {}

        def done(event_id: str, err, _msg) -> None:
            if err is None:
                delivered.add(event_id)
            else:
                errors[event_id] = str(err)[:500]

        try:
            if not self._topics_ready:
                self.ensure_topics(timeout=self.flush_seconds)
            for item in batch:
                self.producer.produce(
                    item.topic,
                    key=item.key.encode(),
                    value=item.payload.encode(),
                    headers=[
                        ("event_id", item.event_id.encode()),
                        ("correlation_id", (item.correlation_id or "").encode()),
                    ],
                    on_delivery=functools.partial(done, item.event_id),
                )
            self.producer.flush(self.flush_seconds)
        except Exception as exc:  # broker down, queue full, topic creation failed
            log.warning("Kafka publish failed: %s", exc)
            for item in batch:
                if item.event_id not in delivered:
                    errors.setdefault(item.event_id, f"{type(exc).__name__}: {exc}"[:500])
        for item in batch:
            if item.event_id not in delivered and item.event_id not in errors:
                errors[item.event_id] = "no delivery report before the flush timeout"
        return delivered, errors

    def dead_letter(self, topic: str, payload: str, error: str) -> None:
        try:
            self.producer.produce(
                dead_letter_topic(topic),
                value=payload.encode() if isinstance(payload, str) else payload,
                headers=[("error", error[:500].encode())],
            )
            self.producer.flush(2)
        except Exception as exc:
            log.warning("could not write to %s: %s", dead_letter_topic(topic), exc)


_bus: EventBus | None = None


def get_bus() -> EventBus:
    global _bus
    if _bus is None:
        _bus = KafkaBus() if settings.event_bus == "kafka" else InMemoryBus()
    return _bus


def set_bus(bus: EventBus | None) -> None:
    """For tests and for switching buses at startup."""
    global _bus
    _bus = bus
