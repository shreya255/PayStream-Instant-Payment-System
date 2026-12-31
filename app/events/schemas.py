"""Event schemas. Every event is validated when it is written to the outbox and again when
a consumer reads it; anything that does not match goes to the dead-letter queue."""

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

PAYMENT_INITIATED = "payment.initiated"
PAYMENT_COMPLETED = "payment.completed"
PAYMENT_FAILED = "payment.failed"
PAYMENT_REVERSED = "payment.reversed"
FRAUD_DETECTED = "fraud.detected"
NOTIFICATION_REQUESTED = "notification.requested"
RECONCILIATION_REQUESTED = "reconciliation.requested"

TOPICS = (
    PAYMENT_INITIATED,
    PAYMENT_COMPLETED,
    PAYMENT_FAILED,
    PAYMENT_REVERSED,
    FRAUD_DETECTED,
    NOTIFICATION_REQUESTED,
    RECONCILIATION_REQUESTED,
)
Topic = Literal[
    "payment.initiated",
    "payment.completed",
    "payment.failed",
    "payment.reversed",
    "fraud.detected",
    "notification.requested",
    "reconciliation.requested",
]


def dead_letter_topic(topic: str) -> str:
    return f"{topic}.dlq"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PaymentData(_Strict):
    transaction_id: int
    reference: str
    kind: Literal["TRANSFER", "TOP_UP", "PAYOUT"]
    status: str
    previous_status: str | None
    amount_cents: int = Field(gt=0)
    currency: Literal["USD"] = "USD"
    from_account_id: int
    to_account_id: int
    reason: str | None = None


class FraudData(_Strict):
    transaction_id: int
    reference: str
    from_account_id: int
    to_account_id: int
    amount_cents: int = Field(gt=0)
    reasons: list[str] = Field(min_length=1)
    # Added with fraud scoring; absent from events written before it.
    risk_score: int | None = Field(default=None, ge=0, le=100)
    band: Literal["low", "medium", "high", "critical"] | None = None
    action: Literal["approve", "verify", "hold", "review"] | None = None


class NotificationRequestedData(_Strict):
    notification_id: int
    user_id: int
    kind: str
    channel: Literal["email"] = "email"


class ReconciliationRequestedData(_Strict):
    transaction_id: int
    reference: str
    reason: str
    requested_by: str  # system, reconciler, admin:2
    check_now: bool = False


DATA_MODELS: dict[str, type[_Strict]] = {
    PAYMENT_INITIATED: PaymentData,
    PAYMENT_COMPLETED: PaymentData,
    PAYMENT_FAILED: PaymentData,
    PAYMENT_REVERSED: PaymentData,
    FRAUD_DETECTED: FraudData,
    NOTIFICATION_REQUESTED: NotificationRequestedData,
    RECONCILIATION_REQUESTED: ReconciliationRequestedData,
}

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class SchemaError(ValueError):
    pass


class Envelope(_Strict):
    event_id: str
    topic: Topic
    schema_version: Literal[1] = 1
    occurred_at: datetime
    correlation_id: str | None = None
    key: str = Field(min_length=1, max_length=64)
    data: dict

    @model_validator(mode="after")
    def _check(self) -> "Envelope":
        if not _UUID.fullmatch(self.event_id):
            raise ValueError("event_id must be a UUID")
        DATA_MODELS[self.topic].model_validate(self.data)
        return self

    def typed_data(self):
        return DATA_MODELS[self.topic].model_validate(self.data)

    def to_json(self) -> str:
        return self.model_dump_json()


def build(topic: str, key: str, data: BaseModel | dict, correlation_id: str | None) -> Envelope:
    payload = data.model_dump(mode="json") if isinstance(data, BaseModel) else data
    try:
        return Envelope(
            event_id=str(uuid.uuid4()),
            topic=topic,
            occurred_at=datetime.now(UTC),
            correlation_id=correlation_id,
            key=key,
            data=payload,
        )
    except ValidationError as exc:
        raise SchemaError(f"invalid {topic} event: {exc.errors()[0]['msg']}") from exc


def parse(raw: bytes | str) -> Envelope:
    try:
        return Envelope.model_validate(json.loads(raw))
    except (ValidationError, ValueError, TypeError) as exc:
        raise SchemaError(f"event does not match its schema: {str(exc)[:300]}") from exc
