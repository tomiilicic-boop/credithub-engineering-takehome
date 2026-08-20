"""Behaviour spec for the payment webhook you're building.

Contract (see README): POST /webhooks/payments with an X-Webhook-Token header
and a JSON body {external_ref, loan_id, amount, channel?}. A payment is
reconciled ON RECEIPT — recorded and immediately applied or rejected.

- 401 without a valid token.
- On success: the event is "applied", a repayment is recorded, the loan
  balance drops, and the loan closes when fully repaid. Return {event, loan}.
- Reject (status "rejected" + reason, still 200) when it can't be applied: the
  loan isn't active, the loan is unknown, a duplicate external_ref was already
  applied (rails redeliver), or the amount overpays.

These fail against the stub — make them pass, then add your own.
"""

import pytest
import hashlib
import hmac
import time
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal
from app.models import Loan, PaymentEvent, PaymentStatus
from app.auth import WEBHOOK_SIGNING_SECRET

TOK = {"X-Webhook-Token": "dev-webhook-secret"}


def _pay(ref, loan_id, amount, channel="paystack"):
    return {"external_ref": ref, "loan_id": loan_id, "amount": amount, "channel": channel}


def test_webhook_applies_payment_and_reduces_outstanding(client):
    r = client.post("/webhooks/payments", json=_pay("R-1", 1, 20000), headers=TOK)
    assert r.status_code == 200
    assert r.json()["event"]["status"] == "applied"
    assert client.get("/loans/1").json()["outstanding"] == 36000


def test_exact_payoff_closes_loan(client):
    client.post("/webhooks/payments", json=_pay("R-2", 1, 56000), headers=TOK)
    assert client.get("/loans/1").json()["status"] == "paid_off"


def test_fractional_amounts_are_rounded_and_close_cleanly(client):
    db = SessionLocal()
    loan = db.get(Loan, 1)
    loan.principal = 0.3
    loan.total_repayable = 0.3
    db.commit()
    db.close()

    first = client.post("/webhooks/payments", json=_pay("R-float-1", 1, 0.1), headers=TOK)
    second = client.post("/webhooks/payments", json=_pay("R-float-2", 1, 0.2), headers=TOK)

    assert first.json()["event"]["status"] == "applied"
    assert second.json()["event"]["status"] == "applied"
    assert client.get("/loans/1").json()["outstanding"] == 0
    assert client.get("/loans/1").json()["status"] == "paid_off"


def test_multi_partial_payments_close_loan_on_final_payment(client):
    first = client.post("/webhooks/payments", json=_pay("R-partial-1", 1, 20000), headers=TOK)
    second = client.post("/webhooks/payments", json=_pay("R-partial-2", 1, 36000), headers=TOK)

    assert first.json()["event"]["status"] == "applied"
    assert first.json()["loan"]["outstanding"] == 36000
    assert second.json()["event"]["status"] == "applied"
    assert second.json()["loan"]["outstanding"] == 0
    assert second.json()["loan"]["status"] == "paid_off"


def test_payment_after_payoff_is_rejected(client):
    client.post("/webhooks/payments", json=_pay("R-paid-off", 1, 56000), headers=TOK)

    response = client.post("/webhooks/payments", json=_pay("R-after-payoff", 1, 1), headers=TOK)

    assert response.json()["event"]["status"] == "rejected"
    assert response.json()["event"]["reason"] == "loan not active (paid_off)"
    assert client.get("/loans/1").json()["outstanding"] == 0


def test_applied_payment_creates_audit_trail(client):
    response = client.post("/webhooks/payments", json=_pay("R-audit", 1, 100), headers=TOK)

    assert response.json()["event"]["status"] == "applied"
    audit = client.get("/audit-log", params={"entity": "loan"})

    assert audit.status_code == 200
    assert audit.json()[0]["action"] == "payment.reconciled"
    assert audit.json()[0]["entity_id"] == "1"
    assert "R-audit" in audit.json()[0]["detail"]


def test_resend_of_rejected_payment_is_rejected_again(client):
    payload = _pay("R-rejected-resend", 2, 100)
    first = client.post("/webhooks/payments", json=payload, headers=TOK)
    second = client.post("/webhooks/payments", json=payload, headers=TOK)

    assert first.json()["event"]["status"] == "rejected"
    assert first.json()["event"]["reason"] == "loan not active (cancelled)"
    assert second.json()["event"]["status"] == "rejected"
    assert second.json()["event"]["reason"] == "loan not active (cancelled)"
    assert len(client.get("/payment-events").json()) == 2


def test_duplicate_external_ref_is_rejected(client):
    client.post("/webhooks/payments", json=_pay("R-1", 1, 20000), headers=TOK)
    r = client.post("/webhooks/payments", json=_pay("R-1", 1, 20000), headers=TOK)  # redelivery
    assert r.json()["event"]["status"] == "rejected"
    assert client.get("/loans/1").json()["outstanding"] == 36000  # applied once only


def test_database_blocks_two_applied_events_with_same_external_ref(client):
    db = SessionLocal()
    db.add_all([
        PaymentEvent(external_ref="R-db-duplicate", loan_id=1, amount=100, status=PaymentStatus.applied),
        PaymentEvent(external_ref="R-db-duplicate", loan_id=1, amount=100, status=PaymentStatus.applied),
    ])

    with pytest.raises(IntegrityError):
        db.commit()

    db.rollback()
    db.close()


def test_payment_for_cancelled_loan_is_rejected(client):
    r = client.post("/webhooks/payments", json=_pay("R-3", 2, 100), headers=TOK)  # loan 2 cancelled
    assert r.json()["event"]["status"] == "rejected"
    assert client.get("/loans/2").json()["outstanding"] == 11000  # untouched


def test_unknown_loan_is_rejected(client):
    r = client.post("/webhooks/payments", json=_pay("R-4", 999, 100), headers=TOK)
    assert r.json()["event"]["status"] == "rejected"


def test_overpayment_is_rejected(client):
    r = client.post("/webhooks/payments", json=_pay("R-5", 1, 999999), headers=TOK)
    assert r.json()["event"]["status"] == "rejected"
    assert client.get("/loans/1").json()["outstanding"] == 56000  # untouched


@pytest.mark.parametrize("amount", [0, -100])
def test_non_positive_amount_is_rejected_and_does_not_change_loan(client, amount):
    r = client.post("/webhooks/payments", json=_pay(f"R-invalid-{amount}", 1, amount), headers=TOK)

    assert r.status_code == 200
    assert r.json()["event"]["status"] == "rejected"
    assert r.json()["event"]["reason"] == "amount must be greater than zero"
    assert client.get("/loans/1").json()["outstanding"] == 56000


def test_webhook_requires_a_valid_token(client):
    r = client.post("/webhooks/payments", json=_pay("R-6", 1, 100))  # no token
    assert r.status_code == 401


def test_webhook_accepts_a_fresh_hmac_signature(client):
    timestamp = str(int(time.time()))
    payload = _pay("R-signature", 1, 100)
    import json
    raw_body = json.dumps(payload, separators=(",", ":")).encode()
    signature = hmac.new(
        WEBHOOK_SIGNING_SECRET.encode(),
        f"{timestamp}.".encode() + raw_body,
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        "/webhooks/payments",
        content=raw_body,
        headers={"X-Webhook-Timestamp": timestamp, "X-Webhook-Signature": signature},
    )

    assert response.status_code == 200
    assert response.json()["event"]["status"] == "applied"


def test_webhook_rejects_an_expired_hmac_signature(client):
    timestamp = str(int(time.time()) - 301)
    payload = _pay("R-expired-signature", 1, 100)
    import json
    raw_body = json.dumps(payload, separators=(",", ":")).encode()
    signature = hmac.new(
        WEBHOOK_SIGNING_SECRET.encode(),
        f"{timestamp}.".encode() + raw_body,
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        "/webhooks/payments",
        content=raw_body,
        headers={"X-Webhook-Timestamp": timestamp, "X-Webhook-Signature": signature},
    )

    assert response.status_code == 401


# --- provided endpoint (this already passes) ---

def test_feed_endpoint_lists_events(client):
    assert client.get("/payment-events").status_code == 200


def test_demo_reset_is_disabled_without_explicit_dev_flag(client, monkeypatch):
    import app.seed
    monkeypatch.setattr(app.seed, "DEMO_RESET_ENABLED", False)
    response = client.post("/demo/reset", headers=TOK)

    assert response.status_code == 404
