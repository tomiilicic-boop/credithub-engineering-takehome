# CreditHub Take-Home Notes

## Key decisions

- Payments reconcile immediately in `POST /webhooks/payments`; there is no separate apply step.
- Every incoming payment is recorded as a `PaymentEvent`, including rejected payments, so operators can see the complete rail history.
- Only `active` loans accept repayments. Cancelled, paid-off, written-off, and unknown loans are rejected with a reason.
- Overpayments are rejected in full rather than partially applied. This avoids silently creating an unapplied balance or refund obligation that is not represented by the current ledger.
- A repeated `external_ref` is treated as a rail redelivery. If that reference was already applied, the new arrival is rejected and the loan is not changed.
- Successful payments create a `Repayment`, update `total_paid`, close the loan at payoff, and create an audit entry in one transaction.
- Zero and negative amounts are rejected before loan arithmetic.
- Money arithmetic is rounded to two decimal places around the inherited `Float` columns. A production system should use integer minor units or `Decimal` instead.
- Reconciliation decisions now convert request and loan amounts to exact integer kobo with `Decimal` at the boundary; the inherited Float columns remain a documented migration concern.
- Webhook authentication accepts the local shared token for the simulator and provider-style HMAC-SHA256 signatures with a five-minute timestamp window.
- The admin view separates normal operations from reconciliation health, groups rejected payments by reason, and shows the audit timeline.
- The destructive `POST /demo/reset` route is disabled by default, requires the webhook token, and is enabled only by `DEMO_RESET_ENABLED=true` in the local launcher.

## Concurrency and data integrity

The webhook uses `SELECT FOR UPDATE` when loading the loan and rechecks duplicate references after acquiring the loan lock. It also uses a partial unique index so only one event with a given `external_ref` can be `applied`; rejected arrivals remain recordable. The balance update uses compare-and-set semantics (`id`, active status, and previously observed `total_paid`) so SQLite, where `FOR UPDATE` is ignored, cannot silently overwrite a concurrent payment. A failed compare-and-set is recorded as a retryable rejection or duplicate after rechecking the current state.

The index is created for new databases by SQLAlchemy metadata. A production rollout needs a migration that adds it safely after cleaning any existing duplicate applied references.

## Edge cases covered

- Unknown loan
- Cancelled or otherwise non-active loan
- Exact payoff
- Multiple partial repayments
- Payment after payoff
- Overpayment
- Duplicate applied reference
- Resend of a rejected payment
- Zero amount
- Negative amount
- Fractional currency arithmetic
- Missing webhook token
- Fresh HMAC webhook signature
- Expired HMAC webhook signature
- Audit record creation
- Database enforcement for duplicate applied references
- Demo reset disabled without an explicit development flag

## Before shipping to a real lender

- Replace SQLite with PostgreSQL and test true concurrent requests against the production isolation level and migration path.
- Replace `Float` money columns with integer minor units or fixed-precision numeric columns, including a migration for existing data.
- Move both webhook secrets out of source code and rotate them through managed configuration. HMAC replay protection is implemented for the exercise, but provider-specific signing formats and key rotation still need integration.
- Add authentication and authorization for the admin panel and audit endpoint.
- Keep `POST /demo/reset` disabled outside local development; it deletes all demo data.
- Add provider event timestamps, signature metadata, settlement/reversal handling, refund handling, and a durable unmatched-payment workflow.
- Define whether an overpayment should be refunded, held as borrower credit, or manually reviewed.
- Add observability: structured logs, metrics, alerts, correlation IDs, and dead-letter/retry handling.
- Add rate limiting, request-size limits, schema constraints, and stronger validation for external references and channels.
- Add migrations instead of creating tables at application startup.

## AI usage

AI was used as a coding collaborator for repository exploration, implementation suggestions, test-case design, documentation drafting, and verification commands. The resulting code was checked against the existing README contract, the local models and transaction boundaries, the API responses, the frontend behavior, and the automated test suite.

I overrode the initial minimal webhook approach by adding explicit non-positive amount validation, rounding around the inherited float money fields, a post-lock duplicate recheck, rejected-event audit records, an audit-log endpoint, and an operator-focused admin panel. I also checked the running API and frontend separately after the test suite reset the shared development database, then reseeded the demo data before manual verification.

## Verification

- Backend test suite: 18 tests passing.
- Frontend production build: passing with `npm run build`.
- Backend health endpoint: HTTP 200.
- Frontend dev server: HTTP 200.
- Vite proxy routes loan, payment-event, audit-log, and webhook requests to the FastAPI service.
