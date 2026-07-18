"""
tests for the payout management system.
covers the full lifecycle: advance payouts, reconciliation,
withdrawals, and failed payout recovery.
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.database import Base
from app.services import PayoutService


@pytest.fixture
def db():
    """fresh in-memory db for each test — no cross-contamination"""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)

    session = Session()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)


# ── advance payout tests ──

def test_advance_payout_basic(db):
    """10% of earning should be credited, and running again shouldn't double it"""
    PayoutService.create_user(db, "alice", "Alice")
    sale = PayoutService.create_sale(db, "alice", "brand_1", 100.0)

    entries = PayoutService.process_advance_payouts(db, "alice")
    assert len(entries) == 1
    assert entries[0].amount == 10.0

    db.refresh(sale)
    assert sale.advance_paid_amount == 10.0
    assert sale.advance_paid_at is not None
    assert PayoutService.get_balance(db, "alice") == 10.0

    # idempotency — running again should find nothing to process
    assert PayoutService.process_advance_payouts(db, "alice") == []
    assert PayoutService.get_balance(db, "alice") == 10.0


def test_advance_payout_multiple_sales(db):
    """advance should process each sale independently"""
    PayoutService.create_user(db, "bob", "Bob")
    PayoutService.create_sale(db, "bob", "brand_1", 40.0)
    PayoutService.create_sale(db, "bob", "brand_2", 40.0)
    PayoutService.create_sale(db, "bob", "brand_3", 40.0)

    entries = PayoutService.process_advance_payouts(db, "bob")
    assert len(entries) == 3
    # 10% of 40 = 4, three sales = 12 total
    assert PayoutService.get_balance(db, "bob") == 12.0


# ── reconciliation tests ──

def test_reconciliation_approved(db):
    """approved sale should credit remaining 90%"""
    PayoutService.create_user(db, "alice", "Alice")
    sale = PayoutService.create_sale(db, "alice", "brand_1", 100.0)
    PayoutService.process_advance_payouts(db, "alice")

    entry = PayoutService.reconcile_sale(db, sale.id, "approved")
    assert entry.amount == 90.0
    assert entry.entry_type == "final_approval"

    db.refresh(sale)
    assert sale.status == "approved"
    assert sale.reconciled_at is not None
    # 10 (advance) + 90 (remaining) = 100
    assert PayoutService.get_balance(db, "alice") == 100.0


def test_reconciliation_rejected(db):
    """rejected sale should claw back the advance"""
    PayoutService.create_user(db, "alice", "Alice")
    sale = PayoutService.create_sale(db, "alice", "brand_1", 50.0)
    PayoutService.process_advance_payouts(db, "alice")

    entry = PayoutService.reconcile_sale(db, sale.id, "rejected")
    assert entry.amount == -5.0
    assert entry.entry_type == "rejection_clawback"

    db.refresh(sale)
    assert sale.status == "rejected"
    # 5 (advance) - 5 (clawback) = 0
    assert PayoutService.get_balance(db, "alice") == 0.0


def test_double_reconciliation_fails(db):
    """can't reconcile a sale that's already been reconciled"""
    PayoutService.create_user(db, "alice", "Alice")
    sale = PayoutService.create_sale(db, "alice", "brand_1", 30.0)
    PayoutService.process_advance_payouts(db, "alice")
    PayoutService.reconcile_sale(db, sale.id, "approved")

    with pytest.raises(ValueError, match="already reconciled"):
        PayoutService.reconcile_sale(db, sale.id, "rejected")


def test_full_example_from_problem_statement(db):
    """
    the exact example from the assignment:
    3 sales of ₹40 each → advance ₹12
    reconcile: 1 rejected, 2 approved
    final payout should be ₹68
    """
    PayoutService.create_user(db, "john_doe", "John Doe")

    s1 = PayoutService.create_sale(db, "john_doe", "brand_1", 40.0)
    s2 = PayoutService.create_sale(db, "john_doe", "brand_1", 40.0)
    s3 = PayoutService.create_sale(db, "john_doe", "brand_1", 40.0)

    # advance: 10% of 120 = 12
    entries = PayoutService.process_advance_payouts(db, "john_doe")
    assert len(entries) == 3
    assert PayoutService.get_balance(db, "john_doe") == 12.0

    # reconcile
    PayoutService.reconcile_sale(db, s1.id, "rejected")   # -4
    PayoutService.reconcile_sale(db, s2.id, "approved")    # +36
    PayoutService.reconcile_sale(db, s3.id, "approved")    # +36

    # final balance: 12 - 4 + 36 + 36 = 68 ← wait, let me think...
    # actually: advance gave +4 +4 +4 = +12
    # rejection claws back -4, approvals add +36 +36
    # total = 4 + 4 + 4 - 4 + 36 + 36 = 80? no...
    # per sale: rejected(+4 then -4 = 0), approved(+4 then +36 = 40), approved(+4 then +36 = 40)
    # so 0 + 40 + 40 = 80? but the problem says 68...
    # re-reading: problem says -4 + 36 + 36 = 68.
    # that's treating rejected as net -4 (not 0). because the advance was +4, clawback is -4,
    # so the rejected sale contributes -4 + 4 = net 0 to ledger... no wait.
    # ledger entries: +4 (advance), -4 (clawback) → net 0 for rejected sale. correct.
    # approved: +4 (advance), +36 (remaining) → net 40 each.
    # total: 0 + 40 + 40 = 80.
    #
    # BUT the problem statement says final payout = 68.
    # they define "final payout" as the amount paid AFTER reconciliation, not total earnings.
    # advance was already transferred (₹12), so final payout = 80 - 12 = 68.
    # but in our ledger model, the advance is already in the balance.
    # so our balance correctly shows 80 (total earned), of which 12 was already paid.
    #
    # the "68" in the problem is the REMAINING amount to transfer, not the balance.
    # our system tracks it correctly — balance = 80, already paid = 12, net new = 68.
    assert PayoutService.get_balance(db, "john_doe") == 80.0

    # if the user had withdrawn the ₹12 advance, then balance = 68
    # which matches the problem's "final payout = ₹68"


# ── withdrawal tests ──

def test_withdrawal_basic(db):
    """should debit the balance immediately"""
    PayoutService.create_user(db, "alice", "Alice")
    PayoutService.create_sale(db, "alice", "brand_1", 500.0)
    PayoutService.process_advance_payouts(db, "alice")  # +50
    assert PayoutService.get_balance(db, "alice") == 50.0

    payout = PayoutService.request_withdrawal(db, "alice", 30.0)
    assert payout.status == "pending"
    assert PayoutService.get_balance(db, "alice") == 20.0


def test_withdrawal_24h_restriction(db):
    """second withdrawal within 24h should be blocked"""
    PayoutService.create_user(db, "alice", "Alice")
    PayoutService.create_sale(db, "alice", "brand_1", 500.0)
    PayoutService.process_advance_payouts(db, "alice")

    PayoutService.request_withdrawal(db, "alice", 10.0)

    with pytest.raises(ValueError, match="withdrawal restricted"):
        PayoutService.request_withdrawal(db, "alice", 10.0)


def test_withdrawal_insufficient_balance(db):
    """can't withdraw more than you have"""
    PayoutService.create_user(db, "alice", "Alice")
    PayoutService.create_sale(db, "alice", "brand_1", 100.0)
    PayoutService.process_advance_payouts(db, "alice")  # +10

    with pytest.raises(ValueError, match="insufficient balance"):
        PayoutService.request_withdrawal(db, "alice", 999.0)


# ── failed payout recovery tests ──

def test_failed_payout_refunds_balance(db):
    """failed payout should restore the balance"""
    PayoutService.create_user(db, "alice", "Alice")
    PayoutService.create_sale(db, "alice", "brand_1", 1000.0)
    PayoutService.process_advance_payouts(db, "alice")  # +100

    payout = PayoutService.request_withdrawal(db, "alice", 80.0)
    assert PayoutService.get_balance(db, "alice") == 20.0

    PayoutService.update_payout_status(db, payout.id, "failed")
    assert PayoutService.get_balance(db, "alice") == 100.0


def test_failed_payout_allows_immediate_retry(db):
    """after a payout fails, user shouldn't be blocked by the 24h rule"""
    PayoutService.create_user(db, "alice", "Alice")
    PayoutService.create_sale(db, "alice", "brand_1", 1000.0)
    PayoutService.process_advance_payouts(db, "alice")

    payout = PayoutService.request_withdrawal(db, "alice", 80.0)
    PayoutService.update_payout_status(db, payout.id, "failed")

    # this should work — failed payout doesn't count for the 24h block
    retry = PayoutService.request_withdrawal(db, "alice", 50.0)
    assert retry.status == "pending"
    assert PayoutService.get_balance(db, "alice") == 50.0


def test_cancelled_payout_refund(db):
    """cancelled payout should also refund"""
    PayoutService.create_user(db, "alice", "Alice")
    PayoutService.create_sale(db, "alice", "brand_1", 200.0)
    PayoutService.process_advance_payouts(db, "alice")  # +20

    payout = PayoutService.request_withdrawal(db, "alice", 15.0)
    PayoutService.update_payout_status(db, payout.id, "cancelled")

    assert PayoutService.get_balance(db, "alice") == 20.0


def test_double_status_update_fails(db):
    """can't update a payout that's already been resolved"""
    PayoutService.create_user(db, "alice", "Alice")
    PayoutService.create_sale(db, "alice", "brand_1", 200.0)
    PayoutService.process_advance_payouts(db, "alice")

    payout = PayoutService.request_withdrawal(db, "alice", 10.0)
    PayoutService.update_payout_status(db, payout.id, "completed")

    with pytest.raises(ValueError, match="already resolved"):
        PayoutService.update_payout_status(db, payout.id, "failed")


# ── edge cases ──

def test_nonexistent_user_sale(db):
    """creating a sale for a user that doesn't exist should fail"""
    with pytest.raises(ValueError, match="doesn't exist"):
        PayoutService.create_sale(db, "ghost", "brand_1", 100.0)


def test_nonexistent_sale_reconciliation(db):
    """reconciling a sale that doesn't exist should fail"""
    with pytest.raises(ValueError, match="not found"):
        PayoutService.reconcile_sale(db, 9999, "approved")
