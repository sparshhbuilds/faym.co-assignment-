# User Payout Management System

Low-Level Design (LLD) implementation for managing affiliate sale payouts — advance payouts, admin reconciliation, withdrawal management, and failed payout recovery.

Built with **Python**, **FastAPI**, **SQLAlchemy**, and **SQLite**.

---

## Problem Summary

Affiliate sales go through a lifecycle:
1. **Pending** — sale is recorded, user gets a 10% advance payout
2. **Reconciled** — admin marks each sale as approved or rejected
3. **Payout** — user withdraws their balance (max once per 24h)
4. **Recovery** — if a payout fails, the amount is refunded automatically

### Quick Example

3 sales of ₹40 each for `john_doe`:

| Sale | Earning | Advance (10%) | Reconciliation | Net Adjustment |
|------|---------|---------------|----------------|----------------|
| #1   | ₹40     | ₹4            | Rejected       | −₹4            |
| #2   | ₹40     | ₹4            | Approved       | +₹36           |
| #3   | ₹40     | ₹4            | Approved       | +₹36           |

**Final Payout = −₹4 + ₹36 + ₹36 = ₹68**

---

## Project Structure

```
├── app/
│   ├── __init__.py
│   ├── database.py      # SQLite connection & session management
│   ├── models.py         # ORM models (User, Sale, Payout, LedgerEntry)
│   ├── schemas.py        # Pydantic request/response schemas
│   ├── services.py       # Core business logic
│   ├── main.py           # FastAPI routes
│   └── seed.py           # Demo script (runs the problem statement example)
├── tests/
│   ├── __init__.py
│   └── test_payout_system.py   # 13 test cases
├── requirements.txt
└── README.md
```

---

## Setup

```bash
# install dependencies
pip install -r requirements.txt

# run the demo (walks through the problem statement example)
python -m app.seed

# start the API server
uvicorn app.main:app --reload

# run tests
python -m pytest tests/ -v
```

The API docs are auto-generated at `http://localhost:8000/docs` (Swagger UI).

---

## Database Schema

Four tables with a **ledger-based balance system** — balance is never stored directly, it's always `SUM(ledger_entries.amount)` for a given user.

### Why a ledger instead of a balance column?

A single `balance` field is easy to corrupt — race conditions, missed updates, no audit trail. With a ledger, every ₹ movement is an immutable row. The balance is always derivable and auditable.

```
┌──────────┐     ┌──────────────┐     ┌────────────────┐
│  users   │────<│    sales     │────<│ ledger_entries  │
│          │     │              │     │                 │
│ id (PK)  │     │ id (PK)      │     │ id (PK)         │
│ name     │     │ user_id (FK) │     │ user_id (FK)    │
│          │     │ brand        │     │ sale_id (FK)    │
│          │     │ status       │     │ payout_id (FK)  │
│          │     │ earning      │     │ amount (+/-)    │
│          │────<│ advance_paid │     │ entry_type      │
│          │     │              │     │ description     │
│          │     └──────────────┘     └────────────────┘
│          │
│          │────<┌──────────────┐
│          │     │   payouts    │
│          │     │              │
│          │     │ id (PK)      │
│          │     │ user_id (FK) │
│          │     │ amount       │
│          │     │ status       │
│          │     └──────────────┘
└──────────┘
```

### Indexes

| Table | Index | Purpose |
|-------|-------|---------|
| `sales` | `(user_id, status)` | Fast lookup of pending sales for advance processing |
| `payouts` | `(user_id, created_at)` | Enforce 24-hour withdrawal window |
| `ledger_entries` | `(user_id)` | Balance calculation via SUM |

---

## API Endpoints

### Users
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/users` | Register a new user |
| GET | `/users/{user_id}` | Get user details + balance |

### Sales
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/sales` | Record a new pending sale |
| GET | `/sales?user_id=&status=` | List sales with optional filters |

### Advance Payouts
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/advance-payouts?user_id=` | Process 10% advance for eligible sales |

### Reconciliation
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/reconcile` | Bulk reconcile sales (approved/rejected) |

### Withdrawals
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/withdrawals` | Request a balance withdrawal |
| POST | `/payouts/{id}/status` | Update payout status (bank callback) |

### Ledger & Dashboard
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/ledger/{user_id}` | Full transaction history |
| GET | `/dashboard/{user_id}` | Aggregated user overview |

---

## Business Rules Implementation

### 1. Advance Payout (10%)
- Every pending sale is eligible for a one-time 10% advance
- Once `advance_paid_amount > 0`, the sale is skipped on subsequent runs
- Row-level locking (`SELECT ... FOR UPDATE`) prevents double-processing in concurrent environments

### 2. Reconciliation
- **Approved**: credits remaining 90% → `earning - advance_paid_amount`
- **Rejected**: claws back the advance → negative ledger entry of `-advance_paid_amount`
- A sale can only be reconciled once (pending → approved/rejected)

### 3. Withdrawal Restrictions
- Balance check before allowing withdrawal
- Only one withdrawal per 24 hours
- The 24h check only looks at `pending` and `completed` payouts — failed/cancelled ones don't block retries

### 4. Failed Payout Recovery
- When a payout is marked as `failed`, `cancelled`, or `rejected`:
  - A positive ledger entry is created (refund)
  - The user's balance is restored
  - The user can immediately retry withdrawal (not blocked by 24h rule)

---

## Edge Cases Handled

| Scenario | Handling |
|----------|----------|
| Advance job runs multiple times | Idempotent — `advance_paid_amount == 0` filter |
| Concurrent advance processing | Row-level locking via `with_for_update()` |
| Double reconciliation attempt | Raises error if sale status ≠ pending |
| Withdrawal with insufficient balance | Raises error with available balance info |
| Two withdrawals within 24h | Blocked with time-remaining message |
| Payout fails after withdrawal | Balance restored, 24h block lifted |
| Negative balance after rejection | Allowed — user must earn more before next withdrawal |
| Sale for nonexistent user | Raises validation error |
| Status update on resolved payout | Raises error — can't update completed/failed payouts |

---

## Design Decisions & Trade-offs

1. **Ledger-based balance over stored balance**: Slower reads (requires SUM aggregation) but eliminates drift, race conditions, and provides full auditability. In production, you'd add a materialized/cached balance that's updated transactionally alongside ledger inserts.

2. **SQLite over Postgres**: Zero-config, portable, good enough for the assignment. The `with_for_update()` calls are no-ops on SQLite but demonstrate the correct pattern for production databases.

3. **Single service class**: Keeps things simple for an LLD assignment. In a larger system, you'd split into `AdvancePayoutService`, `ReconciliationService`, `WithdrawalService` etc.

4. **Immediate debit on withdrawal request**: The balance is debited when the withdrawal is requested (not when it's completed). This prevents the user from spending the same money twice if there's a delay in processing.

5. **24h rule checks only pending/completed payouts**: Failed payouts don't count against the rate limit, so users aren't punished for gateway failures they didn't cause.

---

## Running Tests

```bash
python -m pytest tests/ -v
```

13 test cases covering:
- Advance payout basics & idempotency
- Multi-sale advance processing
- Approved reconciliation
- Rejected reconciliation (clawback)
- Double reconciliation prevention
- The exact example from the problem statement
- Basic withdrawal
- 24-hour withdrawal restriction
- Insufficient balance check
- Failed payout refund
- Failed payout immediate retry
- Cancelled payout refund
- Double status update prevention
- Nonexistent entity validation
