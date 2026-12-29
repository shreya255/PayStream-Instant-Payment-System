"""Consumes PayStream's events from Kafka: python -m app.events.kafka_worker

One consumer group per PayStream consumer, so each sees every event of its topics. An
offset is committed only after the event is processed (or dead-lettered), so a crash
means redelivery, which the consumer's idempotency check absorbs: at-least-once
delivery, effectively-once database effects. That is not exactly-once processing, and
side effects outside the database (a push, an email) can repeat.
"""

import logging
import signal
import threading

from app.config import settings
from app.events.consumers import REGISTRY, Consumer, _load_handlers, process

log = logging.getLogger("paystream.kafka")


def run_consumer(
    c: Consumer,
    stop: threading.Event,
    bootstrap: str | None = None,
    max_messages: int | None = None,
    idle_timeout: float | None = None,
) -> dict[str, int]:
    """Polls until stopped (or, for tests, until max_messages or idle_timeout)."""
    import time

    from confluent_kafka import Consumer as KafkaConsumer
    from confluent_kafka import KafkaError

    kc = KafkaConsumer(
        {
            "bootstrap.servers": bootstrap or settings.kafka_bootstrap_servers,
            "group.id": f"paystream-{c.name}",
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
            "client.id": f"paystream-{c.name}",
        }
    )
    kc.subscribe(list(c.topics))
    counts: dict[str, int] = {}
    seen, last = 0, time.monotonic()
    try:
        while not stop.is_set():
            msg = kc.poll(0.5)
            if msg is None:
                if idle_timeout is not None and time.monotonic() - last > idle_timeout:
                    break
                continue
            if msg.error():
                if msg.error().code() != KafkaError._PARTITION_EOF:
                    log.warning("Kafka error for %s: %s", c.name, msg.error())
                continue
            outcome = process(c, msg.value(), msg.topic())
            counts[outcome] = counts.get(outcome, 0) + 1
            kc.commit(message=msg, asynchronous=False)
            seen, last = seen + 1, time.monotonic()
            if max_messages is not None and seen >= max_messages:
                break
    finally:
        kc.close()
    return counts


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    _load_handlers()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    threads = [
        threading.Thread(target=run_consumer, args=(c, stop), name=c.name, daemon=True)
        for c in REGISTRY.values()
    ]
    for t in threads:
        t.start()
    log.info("consuming %s from %s", ", ".join(REGISTRY), settings.kafka_bootstrap_servers)
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
