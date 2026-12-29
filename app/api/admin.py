"""Administration: review queues, reconciliation controls, ledger checks, dead letters,
the audit log and system status. Every route needs an administrator; refusals are audited.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select

from app.api.deps import Admin, Db
from app.config import settings
from app.events.consumers import retry_dead_letter
from app.events.publisher import backlog
from app.infra.store import store
from app.jobs import status as job_status
from app.models import (
    AuditLog,
    DeadLetter,
    ReconciliationAttempt,
    SimBankPayment,
    Status,
    Transaction,
    User,
)
from app.schemas import (
    AdminTxnDetail,
    AuditOut,
    AuditPage,
    BankRecordOut,
    CheckOut,
    DeadLetterOut,
    JournalOut,
    LedgerReportOut,
    ReconciliationOut,
    ResolveIn,
    ResolveOut,
    SystemOut,
    TxnView,
)
from app.services import audit, history, ledger, settlement
from app.services.lifecycle import HOLDING

router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])
Bank = Annotated[settlement.Bank, Depends(settlement.get_bank)]


def _view(db: Db, txn_id: int) -> TxnView:
    view = history.get_view(db, txn_id, 0, admin=True)
    if view is None:
        raise HTTPException(404, "Transaction not found.")
    return view


def _check_out(a: ReconciliationAttempt, reference: str | None = None) -> CheckOut:
    return CheckOut(
        transaction_id=a.transaction_id,
        reference=reference,
        attempt=a.attempt,
        bank_status=a.bank_status,
        outcome=a.outcome,
        actor=a.actor,
        note=a.note,
        next_attempt_at=a.next_attempt_at,
        created_at=a.created_at,
    )


@router.get("/review")
def review_queue(db: Db, admin: Admin) -> dict[str, list[TxnView]]:
    """Transfers the fraud rules flagged, and payments still waiting on the bank."""
    flagged = db.scalars(
        select(Transaction.id).where(Transaction.fraud_flagged).order_by(Transaction.id.desc())
    ).all()
    held = db.scalars(
        select(Transaction.id)
        .where(Transaction.status.in_([*HOLDING]))
        .order_by(Transaction.id.desc())
    ).all()
    return {
        "flagged": [_view(db, i) for i in list(flagged)[:100]],
        "held": [_view(db, i) for i in list(held)[:100]],
    }


@router.get("/transactions/{txn_id}", response_model=AdminTxnDetail)
def transaction_detail(txn_id: int, db: Db, admin: Admin):
    """Everything about one payment: status history, ledger journals, bank checks."""
    view = _view(db, txn_id)
    checks = db.scalars(
        select(ReconciliationAttempt)
        .where(ReconciliationAttempt.transaction_id == txn_id)
        .order_by(ReconciliationAttempt.id)
    ).all()
    bank = db.scalar(select(SimBankPayment).where(SimBankPayment.payment_ref == txn_id))
    return AdminTxnDetail(
        transaction=view,
        timeline=history.timeline(db, txn_id, None, admin=True),
        journals=[JournalOut.model_validate(j) for j in ledger.entries_for(db, txn_id)],
        checks=[_check_out(c, view.reference) for c in checks],
        bank=None
        if bank is None
        else BankRecordOut(
            scenario=bank.scenario,
            booked=bank.booked,
            first_contact_at=bank.first_contact_at,
            settles_at=bank.settles_at,
        ),
    )


# --- reconciliation -------------------------------------------------------------


@router.get("/reconciliation", response_model=ReconciliationOut)
def reconciliation(db: Db, admin: Admin):
    """Payments whose outcome is not settled yet, and the latest checks with the bank."""
    held = db.scalars(
        select(Transaction.id)
        .where(Transaction.status.in_([*HOLDING, Status.REFUND_PENDING]))
        .order_by(Transaction.needs_review.desc(), Transaction.id.desc())
        .limit(200)
    ).all()
    recent = db.execute(
        select(ReconciliationAttempt, Transaction.reference)
        .join(Transaction, Transaction.id == ReconciliationAttempt.transaction_id)
        .order_by(ReconciliationAttempt.id.desc())
        .limit(50)
    ).all()
    return ReconciliationOut(
        counts=settlement.held_summary(db),
        held=[_view(db, i) for i in held],
        recent_checks=[_check_out(a, ref) for a, ref in recent],
    )


@router.post("/transactions/{txn_id}/reconcile", response_model=TxnView)
def reconcile(txn_id: int, request: Request, db: Db, admin: Admin, bank: Bank):
    """Asks the bank about this payment now, and applies its answer."""
    try:
        txn = settlement.reconcile(db, txn_id, bank, actor=f"admin:{admin.id}")
    except LookupError as exc:
        raise HTTPException(404, "Transaction not found.") from exc
    audit.record(
        db,
        "admin.reconcile",
        actor_user_id=admin.id,
        target_type="transaction",
        target_id=txn_id,
        request=request,
        details={"status": txn.status},
    )
    db.commit()
    return _view(db, txn_id)


@router.post("/transactions/{txn_id}/resolve", response_model=ResolveOut)
def resolve(txn_id: int, body: ResolveIn, request: Request, db: Db, admin: Admin, bank: Bank):
    """Records the outcome of a payment the bank cannot confirm, from outside evidence
    (a bank statement, a call). The bank is asked first: if it answers, its answer is
    applied instead. Needs a note saying what the decision is based on."""
    outcome = Status.COMPLETED if body.outcome == "COMPLETED" else Status.FAILED
    try:
        txn, decided_by = settlement.resolve_manually(
            db, txn_id, outcome, body.note, admin.id, bank
        )
    except LookupError as exc:
        raise HTTPException(404, "Transaction not found.") from exc
    audit.record(
        db,
        "admin.resolve",
        actor_user_id=admin.id,
        target_type="transaction",
        target_id=txn_id,
        request=request,
        details={"asked": body.outcome, "status": txn.status, "decided_by": decided_by},
    )
    db.commit()
    return ResolveOut(transaction=_view(db, txn_id), decided_by=decided_by)


# --- ledger -------------------------------------------------------------------


@router.get("/ledger/verify", response_model=LedgerReportOut)
def verify_ledger(db: Db, admin: Admin):
    """Recomputes every balance from the ledger entries and compares (read-only)."""
    report = ledger.verify(db)
    db.commit()
    return LedgerReportOut(balanced=report.balanced, **report.__dict__)


# --- events -------------------------------------------------------------------


@router.get("/dead-letters", response_model=list[DeadLetterOut])
def dead_letters(db: Db, admin: Admin, include_resolved: bool = False):
    query = select(DeadLetter)
    if not include_resolved:
        query = query.where(DeadLetter.resolved_at.is_(None))
    return db.scalars(query.order_by(DeadLetter.id.desc()).limit(100)).all()


@router.post("/dead-letters/{letter_id}/retry", response_model=DeadLetterOut)
def retry(letter_id: int, request: Request, db: Db, admin: Admin):
    letter = db.get(DeadLetter, letter_id)
    if letter is None:
        raise HTTPException(404, "Dead letter not found.")
    if letter.resolved_at is not None:
        raise HTTPException(409, "This event was already handled.")
    db.commit()
    outcome = retry_dead_letter(db, letter)
    audit.record(
        db,
        "admin.dead_letter_retry",
        actor_user_id=admin.id,
        target_type="dead_letter",
        target_id=letter_id,
        request=request,
        details={"outcome": outcome},
    )
    db.commit()
    return db.get(DeadLetter, letter_id)


# --- audit and system -----------------------------------------------------------


@router.get("/audit", response_model=AuditPage)
def audit_log(
    db: Db,
    admin: Admin,
    action: Annotated[str | None, Query(max_length=64)] = None,
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    query = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_user_id)
    if action:
        query = query.where(AuditLog.action.startswith(action, autoescape=True))
    if before_id:
        query = query.where(AuditLog.id < before_id)
    rows = db.execute(query.order_by(AuditLog.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditPage(
        items=[
            AuditOut(
                id=a.id,
                actor=email,
                action=a.action,
                outcome=a.outcome,
                target_type=a.target_type,
                target_id=a.target_id,
                ip=a.ip,
                request_id=a.correlation_id,
                details=a.details,
                created_at=a.created_at,
            )
            for a, email in rows
        ],
        next_before_id=rows[-1][0].id if more and rows else None,
    )


@router.get("/system", response_model=SystemOut)
def system(db: Db, admin: Admin):
    """Where events, caches and background jobs stand."""
    open_letters = db.scalar(
        select(func.count()).select_from(DeadLetter).where(DeadLetter.resolved_at.is_(None))
    )
    return SystemOut(
        database=db.get_bind().dialect.name,
        store=store.ping(),
        event_bus=settings.event_bus,
        jobs_in_process=settings.run_jobs_in_process,
        outbox=backlog(db),
        dead_letters_open=open_letters,
        reconciliation=settlement.held_summary(db),
        jobs=job_status(),
    )
