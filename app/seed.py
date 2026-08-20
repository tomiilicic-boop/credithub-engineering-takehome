"""Seed synthetic loans + a little payment history.

Run once before starting the app:  python -m app.seed

The seeded events are already reconciled (applied/rejected) — they're history,
so the feed isn't empty on first load. New payments arrive via the webhook (the
"Simulate incoming payment" button).
"""

import os

from fastapi import APIRouter, Depends, HTTPException

try:
    from .auth import require_webhook_token
    from .db import Base, SessionLocal, engine
    from .models import AuditLog, Loan, LoanStatus, PaymentEvent, PaymentStatus
except ImportError:
    # Allow running this file directly (e.g. `python app/seed.py`) as well as
    # running as a package module (`python -m app.seed`). Direct script mode
    # may not support relative imports, so fall back to absolute imports.
    from auth import require_webhook_token
    from db import Base, SessionLocal, engine
    from models import AuditLog, Loan, LoanStatus, PaymentEvent, PaymentStatus

router = APIRouter()
DEMO_RESET_ENABLED = os.getenv("DEMO_RESET_ENABLED", "false").lower() == "true"


def seed() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    db.query(AuditLog).delete()
    db.query(PaymentEvent).delete()
    db.query(Loan).delete()

    loans = [
        Loan(id=1, borrower_name="Adaeze Okafor", principal=100000, total_repayable=112000, total_paid=0, status=LoanStatus.active),
        Loan(id=2, borrower_name="Bola Adeyemi", principal=50000, total_repayable=56000, total_paid=28000, status=LoanStatus.active),
        Loan(id=3, borrower_name="Chidi Nwosu", principal=200000, total_repayable=224000, total_paid=224000, status=LoanStatus.paid_off),
        Loan(id=4, borrower_name="Fatima Bello", principal=75000, total_repayable=84000, total_paid=0, status=LoanStatus.cancelled),
        Loan(id=5, borrower_name="Emeka Obi", principal=300000, total_repayable=339000, total_paid=100000, status=LoanStatus.written_off),
        Loan(id=6, borrower_name="Ngozi Eze", principal=33333, total_repayable=37333.33, total_paid=0, status=LoanStatus.active),
    ]
    db.add_all(loans)

    # History — already reconciled (consistent with the loan balances above).
    events = [
        PaymentEvent(external_ref="PSK-8001", loan_id=2, amount=28000, channel="paystack", status=PaymentStatus.applied),
        PaymentEvent(external_ref="PSK-8002", loan_id=3, amount=224000, channel="gsi", status=PaymentStatus.applied),
        PaymentEvent(external_ref="PSK-8003", loan_id=4, amount=5000, channel="cbs",
                     status=PaymentStatus.rejected, reason="loan is cancelled, not active"),
    ]
    db.add_all(events)
    db.commit()
    print(f"seeded {len(loans)} loans and {len(events)} historical payment events")
    db.close()


@router.post("/demo/reset")
def reset_demo(_token: str = Depends(require_webhook_token)):
    """Reset local demo data to the canonical seeded dataset."""
    if not DEMO_RESET_ENABLED:
        raise HTTPException(status_code=404, detail="demo reset is disabled")
    seed()
    return {"status": "ok", "message": "demo data reset"}


if __name__ == "__main__":
    seed()
