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
- The admin view separates normal operations from reconciliation health, groups rejected payments by reason, and shows the audit timeline.

## Concurrency and data integrity

The webhook uses `SELECT FOR UPDATE` when loading the loan and rechecks duplicate references after acquiring the loan lock. This serializes concurrent reconciliation attempts on PostgreSQL. The exercise uses SQLite, where locking behavior is more limited and effectively single-writer; production should run this flow on PostgreSQL and add a database-backed idempotency constraint or equivalent locking strategy.

The current `external_ref` column remains non-unique so duplicate arrivals can be recorded as rejected events. A production design should enforce uniqueness for successfully applied idempotency keys at the database level, with a transaction-safe conflict-handling path.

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
- Audit record creation

## Before shipping to a real lender

- Replace SQLite with PostgreSQL and test true concurrent requests against the production isolation level.
- Replace `Float` money columns with integer minor units or fixed-precision numeric columns, including a migration for existing data.
- Move the webhook secret out of source code and use provider signature verification with replay protection and secret rotation.
- Add authentication and authorization for the admin panel and audit endpoint.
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
