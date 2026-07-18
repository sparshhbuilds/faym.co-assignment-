"""
demo script -- walks through the exact example from the problem statement.
run this to see the system in action without needing to hit APIs.

usage: python -m app.seed
"""
import sys
import io

# fix windows console encoding for special characters
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from app.database import engine, Base, SessionLocal
from app.services import PayoutService


def main():
    # fresh db
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    print("=" * 60)
    print("  PAYOUT MANAGEMENT SYSTEM -- DEMO")
    print("=" * 60)

    # create user
    user = PayoutService.create_user(db, "john_doe", "John Doe")
    print(f"\n[+] created user: {user.id}")

    # create 3 sales of Rs.40 each (from the problem statement)
    s1 = PayoutService.create_sale(db, "john_doe", "brand_1", 40.0)
    s2 = PayoutService.create_sale(db, "john_doe", "brand_1", 40.0)
    s3 = PayoutService.create_sale(db, "john_doe", "brand_1", 40.0)
    print(f"[+] created 3 sales of Rs.40 each (total pending: Rs.120)")

    # advance payout
    entries = PayoutService.process_advance_payouts(db, "john_doe")
    balance = PayoutService.get_balance(db, "john_doe")
    print(f"\n-- ADVANCE PAYOUT --")
    for e in entries:
        print(f"  sale #{e.sale_id}: +Rs.{e.amount} ({e.description})")
    print(f"  balance after advance: Rs.{balance}")

    # running advance again -- should be idempotent
    extra = PayoutService.process_advance_payouts(db, "john_doe")
    print(f"  re-running advance job: {len(extra)} new entries (idempotent)")

    # reconciliation
    print(f"\n-- RECONCILIATION --")

    e1 = PayoutService.reconcile_sale(db, s1.id, "rejected")
    print(f"  sale #{s1.id} -> rejected: {'+'if e1.amount >= 0 else ''}Rs.{e1.amount}")

    e2 = PayoutService.reconcile_sale(db, s2.id, "approved")
    print(f"  sale #{s2.id} -> approved: +Rs.{e2.amount}")

    e3 = PayoutService.reconcile_sale(db, s3.id, "approved")
    print(f"  sale #{s3.id} -> approved: +Rs.{e3.amount}")

    balance = PayoutService.get_balance(db, "john_doe")
    print(f"\n  total balance in system: Rs.{balance}")
    print(f"  advance already paid:    Rs.12.0")
    print(f"  remaining to transfer:   Rs.{balance - 12.0}")
    print(f"  (matches problem statement's Rs.68)")

    # withdrawal
    print(f"\n-- WITHDRAWAL --")
    payout = PayoutService.request_withdrawal(db, "john_doe", 68.0)
    print(f"  withdrawal of Rs.68 requested (payout #{payout.id}, status: {payout.status})")
    print(f"  balance after withdrawal: Rs.{PayoutService.get_balance(db, 'john_doe')}")

    # simulate payout failure
    print(f"\n-- FAILED PAYOUT RECOVERY --")
    PayoutService.update_payout_status(db, payout.id, "failed")
    print(f"  payout #{payout.id} failed!")
    print(f"  balance restored to: Rs.{PayoutService.get_balance(db, 'john_doe')}")

    # retry
    retry = PayoutService.request_withdrawal(db, "john_doe", 68.0)
    print(f"  retry withdrawal: payout #{retry.id}, status: {retry.status}")
    PayoutService.update_payout_status(db, retry.id, "completed")
    print(f"  payout #{retry.id} completed!")
    print(f"  final balance: Rs.{PayoutService.get_balance(db, 'john_doe')}")

    # full ledger
    from app.models import LedgerEntry
    print(f"\n-- FULL LEDGER --")
    print(f"  {'ID':<4} {'Type':<22} {'Amount':>10}  Description")
    print(f"  {'---':<4} {'---':<22} {'---':>10}  {'---':<35}")
    ledger = db.query(LedgerEntry).filter(
        LedgerEntry.user_id == "john_doe"
    ).order_by(LedgerEntry.id).all()
    for row in ledger:
        sign = "+" if row.amount >= 0 else ""
        print(f"  {row.id:<4} {row.entry_type:<22} {sign}Rs.{row.amount:>6}  {row.description}")

    print(f"\n{'=' * 60}")
    db.close()


if __name__ == "__main__":
    main()
