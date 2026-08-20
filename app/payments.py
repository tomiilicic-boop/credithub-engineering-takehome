"""Payment ingestion + reconciliation.

Provided (working): the payments feed (``GET /payment-events``).

>>> YOUR TASK is the webhook that reconciles an incoming payment ON RECEIPT —
    ``POST /webhooks/payments``. See the stub at the bottom and README.md. <<<

The frontend's "Simulate incoming payment" button POSTs a synthetic payment to
this webhook — exactly as a real gateway/rail would. There is no separate
"apply" step: a payment arrives and is reconciled in the same call.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import update
from decimal import Decimal, ROUND_HALF_UP

from .db import get_db
from .models import PaymentEvent, PaymentStatus, Repayment, Loan, LoanStatus
from .auth import require_webhook_token
from .audit import record_audit
from datetime import datetime, timezone

router = APIRouter()


class PaymentIn(BaseModel):
    external_ref: str
    loan_id: int
    amount: float
    channel: str = "paystack"


def _to_kobo(amount: float) -> int:
    """Convert a JSON money amount to exact integer minor units."""
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _from_kobo(amount_kobo: int) -> float:
    return float(Decimal(amount_kobo) / 100)


def _event_out(e: PaymentEvent) -> dict:
    return {
        "id": e.id,
        "external_ref": e.external_ref,
        "loan_id": e.loan_id,
        "amount": e.amount,
        "channel": e.channel,
        "status": e.status.value,
        "reason": e.reason,
        "received_at": e.received_at.isoformat() if e.received_at else None,
        "processed_at": e.processed_at.isoformat() if e.processed_at else None,
    }


def _reject(db, body: PaymentIn, reason: str, loan=None) -> dict:
    """Helper — record a rejected PaymentEvent and return the response."""
    ev = PaymentEvent(
        external_ref=body.external_ref,
        loan_id=body.loan_id,
        amount=body.amount,
        channel=body.channel,
        status=PaymentStatus.rejected,
        reason=reason,
        processed_at=datetime.now(timezone.utc),
    )
    db.add(ev)
    db.flush()

    record_audit(
        db,
        action="payment.rejected",
        entity="payment_event",
        entity_id=ev.id,
        actor="webhook",
        detail=f"rejected {body.amount} for loan {body.loan_id}: {reason}",
    )
    db.commit()

    result = {"event": _event_out(ev)}
    if loan is not None:
        result["loan"] = {
            "id": loan.id,
            "outstanding": loan.outstanding,
            "status": loan.status.value,
        }
    return result


# ---------------------------------------------------------------------------
# Read endpoints
# ---------------------------------------------------------------------------

@router.get("/payment-events")
def list_payment_events(db=Depends(get_db)):
    """The payments feed (newest first) — provided."""
    events = db.query(PaymentEvent).order_by(PaymentEvent.id.desc()).all()
    return [_event_out(e) for e in events]


# ---------------------------------------------------------------------------
# Webhook — reconcile on receipt
# ---------------------------------------------------------------------------

@router.post("/webhooks/payments")
def receive_payment(body: PaymentIn, db=Depends(get_db), _token: str = Depends(require_webhook_token)):
    """Record an incoming payment and reconcile it immediately.

    Behaviour:
    - 401 if webhook token invalid (handled by dependency)
    - create a PaymentEvent row for the incoming payload
    - apply -> create Repayment, update loan.total_paid, close loan on exact payoff
    - reject -> leave loan untouched, record reason on the event
    Returns: {event, loan?}

    Concurrency note:
    We acquire a row-level lock on the loan (SELECT … FOR UPDATE) so that two
    webhooks racing on the same loan are serialised.  On SQLite this degrades
    to a table-level lock, which is fine for a single-writer DB; on PostgreSQL
    it gives true row-level serialisation.
    """
    now = datetime.now(timezone.utc)
    amount_kobo = _to_kobo(body.amount)

    # Amounts must represent an actual payment. Record invalid arrivals for
    # operational visibility, but never allow them into loan arithmetic.
    if amount_kobo <= 0:
        return _reject(db, body, "amount must be greater than zero")

    # ------------------------------------------------------------------
    # 1. Duplicate check — has this external_ref already been applied?
    # ------------------------------------------------------------------
    existing_applied = db.query(PaymentEvent).filter(
        PaymentEvent.external_ref == body.external_ref,
        PaymentEvent.status == PaymentStatus.applied,
    ).with_for_update().first()

    if existing_applied:
        return _reject(db, body, "duplicate external_ref: already applied")

    # ------------------------------------------------------------------
    # 2. Lookup loan — with row-level lock for concurrency safety
    # ------------------------------------------------------------------
    loan = (
        db.query(Loan)
        .filter(Loan.id == body.loan_id)
        .with_for_update()          # serialize concurrent webhooks on this loan
        .first()
    )

    if loan is None:
        return _reject(db, body, "loan not found")

    if loan.status != LoanStatus.active:
        return _reject(db, body, f"loan not active ({loan.status.value})", loan)

    # ------------------------------------------------------------------
    # 3. Re-check duplicate AFTER acquiring the loan lock — closes the
    #    race window where two identical webhooks both pass step 1.
    # ------------------------------------------------------------------
    dup_recheck = db.query(PaymentEvent).filter(
        PaymentEvent.external_ref == body.external_ref,
        PaymentEvent.status == PaymentStatus.applied,
    ).with_for_update().first()

    if dup_recheck:
        return _reject(db, body, "duplicate external_ref: already applied", loan)

    # ------------------------------------------------------------------
    # 4. Overpayment check — reject if amount exceeds outstanding
    #    Policy decision: REJECT overpayments rather than partial-apply.
    #    Rationale: in lending, accepting a different amount than what the
    #    rail reported creates a reconciliation discrepancy. Better to
    #    reject and let the borrower or operator re-initiate correctly.
    # ------------------------------------------------------------------
    outstanding_kobo = _to_kobo(loan.total_repayable) - _to_kobo(loan.total_paid)
    amount = _from_kobo(amount_kobo)

    if amount_kobo > outstanding_kobo:
        return _reject(
            db, body,
            f"overpayment: amount {amount} exceeds outstanding {_from_kobo(outstanding_kobo)}",
            loan,
        )

    # ------------------------------------------------------------------
    # 5. Apply payment — all in ONE transaction
    # ------------------------------------------------------------------
    ev = PaymentEvent(
        external_ref=body.external_ref,
        loan_id=body.loan_id,
        amount=amount,
        channel=body.channel,
        status=PaymentStatus.applied,
        processed_at=now,
    )
    db.add(ev)
    db.flush()  # populate ev.id for the repayment FK

    repayment = Repayment(
        loan_id=loan.id,
        payment_event_id=ev.id,
        amount=amount,
    )
    db.add(repayment)

    # Update the balance with compare-and-set semantics. This protects SQLite,
    # where FOR UPDATE is ignored, from silently losing a concurrent payment.
    original_total_paid = _from_kobo(_to_kobo(loan.total_paid))
    new_total_paid = _from_kobo(_to_kobo(original_total_paid) + amount_kobo)

    # Close loan when fully repaid (epsilon handles residual float error)
    new_outstanding_kobo = _to_kobo(loan.total_repayable) - _to_kobo(new_total_paid)
    new_status = LoanStatus.paid_off if new_outstanding_kobo <= 0 else LoanStatus.active
    balance_update = db.execute(
        update(Loan)
        .where(
            Loan.id == loan.id,
            Loan.status == LoanStatus.active,
            Loan.total_paid == original_total_paid,
        )
        .values(total_paid=new_total_paid, status=new_status)
    )

    if balance_update.rowcount != 1:
        db.rollback()
        current_loan = db.get(Loan, body.loan_id)
        if current_loan is not None:
            applied_after_race = db.query(PaymentEvent).filter(
                PaymentEvent.external_ref == body.external_ref,
                PaymentEvent.status == PaymentStatus.applied,
            ).first()
            if applied_after_race:
                return _reject(db, body, "duplicate external_ref: already applied", current_loan)
            if current_loan.status != LoanStatus.active:
                return _reject(db, body, f"loan not active ({current_loan.status.value})", current_loan)
            return _reject(db, body, "concurrent loan update; retry payment", current_loan)
        return _reject(db, body, "loan not found")

    # Keep the in-memory object aligned with the compare-and-set update for the
    # response and audit detail below.
    loan.total_paid = new_total_paid
    loan.status = new_status

    # Audit — inside the same transaction (record_audit does NOT commit)
    record_audit(
        db,
        action="payment.reconciled",
        entity="loan",
        entity_id=loan.id,
        actor="webhook",
        detail=f"applied {amount} from {body.external_ref}; outstanding now {loan.outstanding}",
    )

    db.commit()

    return {
        "event": _event_out(ev),
        "loan": {
            "id": loan.id,
            "outstanding": loan.outstanding,
            "status": loan.status.value,
        },
    }
