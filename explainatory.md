# CreditHub: Full Implementation Walkthrough

This is a decision record for the current repository. It explains the code in
the order a payment moves through the system, then explains the supporting
database, UI, tests, seed/reset behavior, and limitations.

For each important segment:

- **Observation**: what the requirement or current code says.
- **Why**: why the behavior matters.
- **Solution**: the design chosen.
- **Execution**: what the code does.
- **Outcome / if not**: what a user or operator sees, and what would happen if
the condition is not satisfied.

## 1. What the email and README asked for

### Core assignment: reconcile a payment on receipt

**Observation**: The incoming payload is
`{external_ref, loan_id, amount, channel?}`. The assignment requires the
payment to be recorded, matched to a loan, applied or rejected, and audited in
one transaction.

**Why**: A payment system cannot safely accept money first and decide what it
means later. The ledger, balance, status, and audit trail must agree as soon as
the rail event is accepted.

**Solution**: `POST /webhooks/payments` owns the complete reconciliation
workflow. It does not create a queue item for a later apply step.

**Execution**: `app/payments.py:receive_payment` authenticates the request,
validates the amount, checks idempotency, locks and checks the loan, creates
the event and repayment, updates the loan, writes an audit record, and commits.

**Outcome / if not**: An applied response contains the updated event and loan.
A business rejection still returns HTTP 200 with an event status of
`rejected`, because the webhook was received successfully even though the
payment could not be applied. An invalid/missing token returns HTTP 401 before
business processing.

### Two correctness traps

**Observation**: The email specifically calls out subtle payment-processing
correctness, especially redelivery and concurrent requests.

**Why**: Rails retry webhooks. Without idempotency, one payment can reduce a
loan twice. Without locking, two valid payments can both read the same old
balance and make an invalid decision.

**Solution**: Search for applied external references, lock the loan with
`SELECT FOR UPDATE`, and re-check the reference after taking the lock.

**Execution**: The first duplicate query is an early exit. The loan query
serializes callers working on the same loan. The second duplicate query closes
the race window between the first query and the loan lock.

**Outcome / if not**: A redelivered already-applied payment becomes a visible
rejected event and does not create a second repayment. PostgreSQL gives the
intended row-level behavior. SQLite, used by this exercise, has more limited
write locking, so the balance update also uses compare-and-set semantics and
should not be treated as the only production concurrency proof.

### Admin product extension

**Observation**: The email asks for an operator view that puts rejected
payments and reasons front and center, with applied/rejected counts, total
reconciled value, failure rate, and optionally an audit trail.

**Why**: A raw payment feed tells an operator what arrived, but not what needs
attention or whether the system is healthy.

**Solution**: The frontend has Operations and Admin views. Operations supports
normal feed work; Admin summarizes health, groups rejected reasons, and shows
recent audit activity.

**Outcome / if not**: An operator can distinguish successful reconciliation
from exceptions without reading every raw event. The panel is intentionally an
operational view, not a borrower loan-application portal; loan applications
were outside this take-home's stated scope.

## 2. Data lifecycle and why data changes

### The seeded starting state

**Observation**: `app/seed.py` creates six synthetic loans and three historical
payment events. The loans deliberately cover active, partially paid, paid-off,
cancelled, written-off, and fractional-value cases.

**Why**: A dashboard with only one happy-path loan cannot demonstrate the
rejection and admin workflows.

**Solution**: Seed a repeatable demo dataset:

| Loan | Borrower | Status | Total repayable | Total paid |
|---|---|---:|---:|---:|
| 1 | Adaeze Okafor | active | 112,000 | 0 |
| 2 | Bola Adeyemi | active | 56,000 | 28,000 |
| 3 | Chidi Nwosu | paid_off | 224,000 | 224,000 |
| 4 | Fatima Bello | cancelled | 84,000 | 0 |
| 5 | Emeka Obi | written_off | 339,000 | 100,000 |
| 6 | Ngozi Eze | active | 37,333.33 | 0 |

**Execution**: `seed()` deletes audit rows, payment events, and loans, then
inserts the canonical loans and the historical events `PSK-8001`, `PSK-8002`,
and rejected `PSK-8003`.

**Outcome / if not**: Starting the app after seeding gives a meaningful feed.
If the seed command is run again, all local changes are intentionally erased
and the canonical state returns. This is appropriate for a demo reset, not for
production data.

### Why the data changed during development

**Observation**: `takehome.db` is a persistent SQLite file. Tests use a
fixture that drops and recreates tables with only two test loans. The Simulate
button posts real webhook requests that commit into the same file.

**Why**: Test isolation and UI simulation both mutate the local database, so a
refresh does not automatically restore the seed state.

**Solution**: Treat test data, seeded demo data, and simulated runtime data as
three different states. Restore demo state with `python -m app.seed` or the UI
reset action.

**Execution**: `tests/conftest.py` resets the schema before each test. The
frontend's `simulate` and `resend` functions call the real webhook, which
creates committed payment and audit rows. The next page load reads whatever
state is currently in `takehome.db`.

**Outcome / if not**: Seeing `Test One` and `Closed` means tests last reset the
shared database. Seeing `SIM-...` references means the UI generated committed
payments. Seeing the six named borrowers means the seed state is restored.
The `Reset Demo` button now calls `POST /demo/reset`, clears audit/payment
history, runs the same seed logic, and reloads all UI data.

### Reset route safety boundary

**Observation**: `app/seed.py` exposes `POST /demo/reset` for the local UI.

**Why**: A demo user should not need to open a terminal every time they want a
known starting state.

**Solution**: Reuse the one canonical `seed()` function rather than duplicate
the fixture data in frontend code.

**Execution**: The route calls `seed()` and returns `{status: "ok"}`. The Vite
proxy forwards `/demo` to FastAPI. The UI asks for confirmation, disables the
control while resetting, shows a toast, and calls `load()` afterward.

**Outcome / if not**: The UI returns to six loans, three historical events, and
an empty audit timeline. This endpoint is intentionally a local demo feature;
it must be removed or protected by strong admin authorization before any real
deployment because it destructively deletes data.

## 3. Database and models

### `app/db.py`: engine and request sessions

**Observation**: The exercise uses SQLite with SQLAlchemy, `check_same_thread`
disabled, and a `SessionLocal` factory.

**Why**: SQLite gives the take-home zero infrastructure while the SQLAlchemy
session pattern resembles the intended relational production architecture.

**Solution**: Keep one engine and inject one session into each request.

**Execution**: `get_db()` creates a session, yields it to FastAPI, and closes
it in `finally`.

**Outcome / if not**: Normal requests release their session. If a route bypassed
the dependency or failed to close sessions, connections/resources could leak.
The production replacement should be PostgreSQL with a configured pool.

### `app/models.py`: status enums

**Observation**: `LoanStatus` distinguishes active, paid-off, cancelled, and
written-off loans. `PaymentStatus` distinguishes pending, applied, and
rejected events.

**Why**: Reconciliation depends on state, and arbitrary strings invite spelling
and transition errors.

**Solution**: Use string-backed Python enums mapped by SQLAlchemy.

**Execution**: The API converts enum values with `.value`, while the database
stores the enum state.

**Outcome / if not**: The backend and frontend share stable values such as
`active`, `paid_off`, and `rejected`; the UI can map them to human labels.

### `Loan`: balance as derived state

**Observation**: The model stores `total_repayable` and `total_paid`, not a
separately persisted outstanding balance.

**Why**: A separately stored balance can drift from the repayment ledger.

**Solution**: `outstanding` derives `total_repayable - total_paid` and rounds
the result to two decimal places around the inherited `Float` schema.

**Execution**: The webhook rounds the new `total_paid`; the property rounds the
calculated response value.

**Outcome / if not**: The fractional `0.3 - 0.1 - 0.2` case closes correctly
in tests. This reduces display and decision drift but does not make binary
floating point suitable for real currency. Production should migrate to
integer minor units or fixed-precision numeric/Decimal values.

### `PaymentEvent`: immutable arrival history and idempotency reference

**Observation**: Every rail arrival stores `external_ref`, loan, amount,
channel, status, reason, and timestamps. `external_ref` is not globally unique.

**Why**: Redeliveries are normal and should be visible as separate arrivals,
while the applied money must count only once.

**Solution**: Preserve every arrival as an event, use the applied status plus
external reference to prevent duplicate application, and enforce the applied
reference invariant in the database with a partial unique index.

**Execution**: Applied events have `processed_at`; rejected events also retain
their reason and are never allowed to mutate the loan.

**Outcome / if not**: Operators see both the original applied event and a
rejected resend. The database rejects a second applied row for the same
reference even if application code has a race. A production rollout still
needs a migration to create the index safely for existing data.

### `Repayment`: the money ledger row

**Observation**: A repayment links a loan to the payment event and records the
applied amount.

**Why**: The loan snapshot is not a sufficient transaction ledger.

**Solution**: Create one repayment only for a successful application.

**Execution**: The event is flushed first so its generated ID can be used as
the repayment foreign key; both rows then commit with the loan update.

**Outcome / if not**: Every applied event can be traced to a repayment. A
rejected event has no repayment because no money was applied.

### `AuditLog`: explainability and operator history

**Observation**: Audit rows contain action, entity, entity ID, actor, detail,
and timestamp.

**Why**: A changed balance needs an explanation: which reference caused it,
what happened, and who/what initiated it.

**Solution**: Stage audit rows in the caller's transaction and expose them with
`GET /audit-log`.

**Execution**: `record_audit()` only calls `db.add()` and never commits. The
webhook owns the transaction boundary. Both applied and rejected payment paths
write audit actions. The audit router supports newest-first results, a limit,
and an optional entity filter.

**Outcome / if not**: If the business mutation rolls back, its audit row rolls
back too. That prevents an audit trail from claiming a payment was applied
when the balance update failed.

## 4. Webhook execution, segment by segment

### Request schema and authentication

**Observation**: `PaymentIn` requires reference, loan ID, and amount, with a
default channel. `require_webhook_token` checks `X-Webhook-Token`.

**Why**: The route needs a known input shape and must not allow unauthenticated
callers to mutate financial data.

**Solution**: Let FastAPI/Pydantic reject malformed JSON and use a dependency
for the shared exercise token.

**Execution**: Authentication is resolved before `receive_payment`; mismatch
raises 401. The current token is intentionally a development constant.

**Outcome / if not**: Missing or invalid credentials never create a payment
event. Production should use provider signatures, replay protection, secret
rotation, and configuration-managed secrets.

### `_event_out`: stable API responses

**Observation**: SQLAlchemy enums and datetimes are not ideal raw JSON values.

**Why**: The frontend needs predictable strings and timestamps.

**Solution**: Serialize status with `.value` and timestamps with ISO format.

**Execution**: `_event_out()` returns IDs, reference, loan, amount, channel,
status, reason, received time, and processed time.

**Outcome / if not**: The operations feed can render every state and rejection
reason without knowing SQLAlchemy internals.

### `_reject`: one rejection policy

**Observation**: Unknown loans, invalid states, overpayments, duplicates, and
non-positive amounts all need the same persistence behavior.

**Why**: Repeating event construction, audit writing, flushing, and response
formatting in every branch creates inconsistent rejection behavior.

**Solution**: Centralize it in `_reject(db, body, reason, loan=None)`.

**Execution**: `_reject` creates a rejected event, flushes it to get its ID,
writes `payment.rejected` audit detail, commits, and optionally serializes the
known loan.

**Outcome / if not**: Every rejected arrival remains visible and auditable. An
unknown loan has no loan object to return, so its response contains only the
event.

### Amount validation

**Observation**: A zero or negative amount cannot represent a repayment.

**Why**: Letting it reach arithmetic could create a free balance reduction or
turn a payment into an unauthorized reversal.

**Solution**: Reject `body.amount <= 0` before loan processing.

**Execution**: The request is still recorded through `_reject`; no loan query
or balance mutation happens.

**Outcome / if not**: The UI shows a rejected reason and the loan remains
unchanged. This behavior is covered by parametrized zero and negative tests.

### Duplicate check before the loan lookup

**Observation**: The external reference is the rail's idempotency key.

**Why**: A successful payment must not apply twice, even if the second request
uses a different loan ID or arrives after the loan has changed state.

**Solution**: Search for an applied event with the same reference and lock the
matching event row where the database supports it.

**Execution**: A match immediately calls `_reject` with the duplicate reason.

**Outcome / if not**: A duplicate creates an audit-visible rejected arrival,
but no repayment or balance update.

### Loan lookup and row lock

**Observation**: The loan must exist and be active. Multiple webhooks may hit
the same loan simultaneously.

**Why**: Unknown, closed, or concurrently modified loans cannot safely accept
the payment.

**Solution**: Query by ID with `.with_for_update()`.

**Execution**: Missing loans are rejected as `loan not found`. Any status other
than active is rejected as `loan not active (<status>)`. A loaded loan remains
available for the response.

**Outcome / if not**: Cancelled loan 4 rejects its `PSK-8003` payment because
its status is `cancelled`; its outstanding amount remains unchanged. A paid-off
loan similarly rejects later payments.

### Duplicate re-check after the lock

**Observation**: Two identical requests can both pass a first duplicate query
if they arrive at the same time.

**Why**: A check made before serialization is not enough to prove uniqueness.

**Solution**: Query applied events again after locking the loan.

**Execution**: `dup_recheck` runs after the locked loan lookup and before the
overpayment decision.

**Outcome / if not**: Under PostgreSQL row locking, the second transaction sees
the first transaction's applied result before it can apply a second repayment.
The partial unique index is the database backstop; a production system should
also handle its migration and integrity-error path explicitly.

### Overpayment policy

**Observation**: A rail amount may exceed the current outstanding amount.

**Why**: Silently applying only part of the rail amount would create an
unexplained remainder; applying all of it would create a negative balance.

**Solution**: Reject the whole payment and make the reason explicit.

**Execution**: The rounded amount is compared with rounded outstanding. If it
is larger, `_reject` records `overpayment: amount ... exceeds outstanding ...`.

**Outcome / if not**: The loan remains untouched and the operator can decide
whether to refund, hold credit, or manually reconcile. The current contract
does not invent one of those downstream policies.

### Applied transaction

**Observation**: A valid payment changes event state, repayment ledger, loan
balance, loan status, and audit history.

**Why**: These records describe one financial fact and cannot be allowed to
partially succeed.

**Solution**: Stage all changes in one SQLAlchemy session transaction.

**Execution**: Create applied event, `flush()`, create repayment, round and
increment `total_paid`, calculate rounded new outstanding, set `paid_off` at
zero, stage audit, then call one `db.commit()`.

**Outcome / if not**: A successful response reflects all five changes. If a
database error occurs before commit, the transaction can roll back rather than
leaving an applied event without its repayment or audit row.

### Payoff transition

**Observation**: Fully repaid loans must close and cannot accept more payments.

**Why**: Keeping a zero-balance loan active would permit invalid future events.

**Solution**: Round the new balance and transition when it is zero or below the
small epsilon threshold.

**Execution**: `new_outstanding <= 0 or abs(new_outstanding) < 0.01` sets
`LoanStatus.paid_off`.

**Outcome / if not**: Exact payoff and multi-partial-payoff tests close the
loan; a later payment receives `loan not active (paid_off)`.

## 5. API composition

### `app/loans.py`

**Observation**: Loans have list and detail read routes only.

**Why**: This take-home starts with approved/disbursed loans and asks for
repayment reconciliation, not underwriting or borrower onboarding.

**Solution**: Keep read responsibilities in the loan router and use one
serializer.

**Execution**: `GET /loans` returns all rows; `GET /loans/{loan_id}` uses
`db.get` and returns 404 when missing; `_loan_out` includes computed
outstanding.

**Outcome / if not**: The frontend can render the current servicing portfolio.
A new applicant flow would require separate application/underwriting models
and routes and is intentionally outside this assignment.

### `app/audit.py` and router registration

**Observation**: Audit writing and audit reading have different responsibilities.

**Why**: Payment reconciliation should import a small transaction helper, while
the admin UI should query through an explicit read route.

**Solution**: Keep `record_audit` and `GET /audit-log` in the audit module, then
register `audit_router` in `main.py`.

**Execution**: `main.py` includes loan, payment, audit, and demo-seed routers.

**Outcome / if not**: Incoming payments still create audit rows through
`record_audit`, and the frontend can retrieve them through `/audit-log`.

### CORS and Vite proxy

**Observation**: The frontend runs on port 5137 and the API on port 8137.

**Why**: Separate development origins otherwise require browser CORS handling.

**Solution**: Allow the local frontend origin in FastAPI and proxy API paths in
Vite.

**Execution**: `main.py` installs `CORSMiddleware`. `vite.config.js` proxies
`/loans`, `/payment-events`, `/audit-log`, `/webhooks`, `/demo`, and `/health`.

**Outcome / if not**: Browser calls use relative paths and reach FastAPI without
hardcoding an API origin in React. Production should use an explicit allowed
origin list, not broad development settings.

## 6. Frontend behavior, segment by segment

### API state and initial load

**Observation**: `App.jsx` stores loans, events, audit entries, error state,
busy/reset state, search text, toast state, active tab, and theme state.

**Why**: The UI has multiple independent operational states and needs to
refresh after every mutation.

**Solution**: `load()` fetches loans, payment events, and audit entries in
parallel through `Promise.all`; `useEffect` calls it on mount.

**Execution**: Successful responses populate all three collections. Null data
renders skeletons; rejected fetches render the connection alert.

**Outcome / if not**: A backend outage is visible instead of looking like an
empty portfolio. After a payment or reset, the same loader refreshes the view.

### Operations tab

**Observation**: Operators need the raw feed, live loan balances, simulation,
redelivery, and search.

**Why**: This is the working surface for exercising reconciliation and viewing
individual records.

**Solution**: The Operations tab renders summary stats, a searchable event
table, and a loan table.

**Execution**: `filteredEvents` matches reference, channel, loan ID, status,
and reason. `simulate` chooses a loan and amount, creates a `SIM-...` reference,
and posts to the real webhook. `resend` reuses the original reference to model
rail redelivery.

**Outcome / if not**: Applied and rejected results appear after refresh. Search
does not alter backend data; it only filters the current event list.

### Admin health cards

**Observation**: The admin view calculates applied count, rejected count,
failure rate, and total value of applied payments.

**Why**: Operators need a fast health signal before inspecting individual rows.

**Solution**: Derive these values from the event list instead of maintaining a
second summary table that could drift.

**Execution**: `appliedEvents` and `rejectedEvents` filter by status;
`reconciledTotal` sums applied amounts; `failureRate` is rejected divided by
all events, expressed as a percentage.

**Outcome / if not**: The cards update automatically after every webhook. With
no events, failure rate is safely zero rather than dividing by zero.

### Issues grouped by reason

**Observation**: Many rejected events can have the same reason.

**Why**: An operator needs patterns, not just a long chronological list.

**Solution**: Reduce rejected events into reason groups containing case count,
total value, and latest reference.

**Execution**: `issueGroups` groups by `event.reason`, sorts by count, and the
issues table displays reason, cases, value, latest reference, and loan.

**Outcome / if not**: Duplicate, closed-loan, overpayment, and invalid-amount
problems can be prioritized. If there are no rejections, the panel shows a
positive no-open-issues state.

### Audit timeline

**Observation**: The backend exposes action, detail, actor, entity, and time.

**Why**: Operators need context for why a balance or payment state changed.

**Solution**: Render newest audit entries as a vertical timeline and color
rejections differently from applied activity.

**Execution**: `auditList` maps action text, detail, formatted date, actor, and
status-specific indicator into the timeline.

**Outcome / if not**: A reset clears the timeline; new applied/rejected webhook
calls add visible activity. An empty timeline is treated as a normal empty
state, not an error.

### Toasts and operational feedback

**Observation**: A webhook can return HTTP 200 for either applied or rejected
business outcomes.

**Why**: HTTP success alone does not tell an operator whether money moved.

**Solution**: Parse the returned event and show success or warning toast text.

**Execution**: `send()` checks `data.event.status`, formats the amount, includes
the loan/reference, and refreshes data in `finally`.

**Outcome / if not**: An operator immediately sees “Applied” or “Rejected” even
when the transport request itself succeeded.

### Reset Demo control

**Observation**: Local testing changes persistent data and can make the demo
hard to reproduce.

**Why**: A reviewer needs a known state for a walkthrough.

**Solution**: Add a confirmation-protected header action calling `/demo/reset`.

**Execution**: `resetDemo()` confirms, disables itself, posts to the backend,
shows a toast, reloads all data, and reports failures in the connection alert.

**Outcome / if not**: The reviewer can restore the exact six-loan demo without
using a terminal. The confirmation prevents an accidental destructive click.

### Theme, glass layout, and responsive behavior

**Observation**: The current frontend uses a glass-styled wrapper, navbar,
cards, badges, ambient background, dark/light theme state, and responsive
breakpoints.

**Why**: The admin surface should be legible, scannable, and usable on both
desktop and smaller screens.

**Solution**: CSS variables and component classes define the visual system;
theme preference is stored in `localStorage`; dense tables scroll on mobile
and the admin grid collapses.

**Execution**: `data-theme` selects light/dark selectors. The theme button
updates React state and local storage. CSS media rules adapt the navbar,
admin grid, cards, tables, and controls.

**Outcome / if not**: Reloading preserves the selected theme. Smaller screens
keep table content accessible through horizontal overflow instead of squeezing
financial columns into unreadable widths.

## 7. Tests and what each protects

### Fresh fixture

**Observation**: `tests/conftest.py` drops/recreates tables and inserts one
active and one cancelled loan for every test.

**Why**: Tests must not depend on seed data, test order, or previous UI actions.

**Outcome / if not**: The fixture isolates assertions, but because it uses the
same SQLite file as the running app, running tests during a manual demo can
temporarily replace the demo state. Reseed afterward or use a separate test
database in a stronger setup.

### Core and hardening tests

**Observation**: `tests/test_payments.py` covers successful application, exact
payoff, fractional arithmetic, partial-payoff sequence, post-payoff rejection,
audit creation, rejected resend, duplicate application, cancelled/unknown
loans, overpayment, zero/negative amounts, missing token, and the feed route.

**Why**: Each test protects a financial invariant or a required operator
observable.

**Execution**: Tests use HTTP requests, then inspect response statuses, reasons,
balances, loan status, event count, and audit output. The fractional test
changes a fixture loan to `0.3` and pays `0.1 + 0.2` to expose float drift.

**Outcome / if not**: A regression that applies twice, changes a rejected loan,
fails to close, drops an audit row, or mishandles currency should fail visibly.

### Verification status

The current verified state is:

- Backend suite: 18 tests passing.
- Frontend production build: passing with `npm run build`.
- Backend health check: HTTP 200.
- Frontend dev server: HTTP 200.
- Demo reset route: HTTP 200 and restores six loans.

## 8. What is complete and what is not

### Complete for this take-home

- Immediate payment reconciliation.
- Applied and rejected event history.
- Duplicate/redelivery handling.
- Closed-loan, unknown-loan, overpayment, zero, and negative validation.
- Rounded inherited float arithmetic and fractional regression coverage.
- Transaction-aware repayment and audit writes.
- PostgreSQL-oriented row-locking pattern.
- Audit endpoint and admin issues panel.
- Operations/Admin tabs, search, health cards, timeline, reset control.
- Tests, production build, run instructions, `NOTES.md`, and this explanation.

### Explicitly outside the scope

There is no borrower loan-application or underwriting workflow. The current
`Loan` model represents an approved/disbursed loan. Adding applications would
need a separate application model, pending/approved/rejected transitions,
underwriting rules, approval authorization, disbursement handling, and a new
frontend workflow. The email and README focus on payment-webhook servicing,
not loan origination.

### Production gaps to stand behind

- Replace SQLite and inherited `Float` money columns.
- Add a formal migration for the applied-idempotency index and consider a
  durable idempotency table for provider-specific event state.
- Protect or remove `POST /demo/reset` outside local development.
- Replace the shared development token with provider signature verification,
  replay protection, rotation, and secret configuration.
- Authorize the admin view and audit endpoint.
- Add migrations, structured logs, metrics, alerts, correlation IDs, retries,
  dead-letter handling, reversals, refunds, settlements, and unmatched-payment
  workflows.
- Add real concurrent integration tests against PostgreSQL.

These are conscious boundaries for the timeboxed exercise, not hidden claims
that the demo is production-ready.

## 9. AI usage and judgment

AI helped inspect the repository, trace the payment flow, draft test cases,
implement focused changes, explain code paths, and run verification commands.
The implementation was checked against the README contract, API responses,
database state, frontend behavior, and automated tests.

The important overrides were deliberate: reject non-positive amounts, round
the inherited float arithmetic, add a second duplicate check after the loan
lock, audit rejected events, separate the audit router, build an issues-first
admin view, and add a local reset flow after observing that tests and simulated
payments change the persistent demo database.
