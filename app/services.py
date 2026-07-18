import datetime
from typing import List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.models import User, Sale, Payout, LedgerEntry

ADVANCE_RATE = 0.10  # 10% advance on pending sales


class PayoutService:
    """
    handles all the money logic — advance payouts, reconciliation,
    withdrawals, and failed payout recovery.

    balance is never stored directly. it's always computed as
    SUM(ledger_entries.amount) for a given user. this gives us
    a clean audit trail and avoids drift between a cached balance
    and reality.
    """

    # ── helpers ──

    @staticmethod
    def get_balance(db: Session, user_id: str) -> float:
        """sum of all ledger entries = current withdrawable balance"""
        total = db.query(func.sum(LedgerEntry.amount)) \
                  .filter(LedgerEntry.user_id == user_id) \
                  .scalar()
        return round(total or 0.0, 2)

    @staticmethod
    def get_pending_earnings(db: Session, user_id: str) -> float:
        total = db.query(func.sum(Sale.earning)) \
                  .filter(Sale.user_id == user_id, Sale.status == "pending") \
                  .scalar()
        return round(total or 0.0, 2)

    @staticmethod
    def get_total_advance_paid(db: Session, user_id: str) -> float:
        total = db.query(func.sum(Sale.advance_paid_amount)) \
                  .filter(Sale.user_id == user_id) \
                  .scalar()
        return round(total or 0.0, 2)

    # ── user & sale creation ──

    @staticmethod
    def create_user(db: Session, user_id: str, name: str) -> User:
        user = User(id=user_id, name=name)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def create_sale(db: Session, user_id: str, brand: str, earning: float) -> Sale:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise ValueError(f"user '{user_id}' doesn't exist")

        sale = Sale(user_id=user_id, brand=brand, earning=earning)
        db.add(sale)
        db.commit()
        db.refresh(sale)
        return sale

    # ── advance payout processing ──

    @staticmethod
    def process_advance_payouts(db: Session, user_id: Optional[str] = None) -> List[LedgerEntry]:
        """
        finds all pending sales that haven't received an advance yet
        and credits 10% to each user's ledger.

        safe to run multiple times — once advance_paid_amount > 0,
        the sale won't be picked up again.
        """
        query = db.query(Sale).filter(
            Sale.status == "pending",
            Sale.advance_paid_amount == 0.0,
        )
        if user_id:
            query = query.filter(Sale.user_id == user_id)

        # lock rows to prevent double-processing in concurrent scenarios
        eligible = query.with_for_update().all()
        entries = []

        for sale in eligible:
            advance = round(sale.earning * ADVANCE_RATE, 2)

            # mark the sale so it won't be processed again
            sale.advance_paid_amount = advance
            sale.advance_paid_at = datetime.datetime.utcnow()

            entry = LedgerEntry(
                user_id=sale.user_id,
                sale_id=sale.id,
                amount=advance,
                entry_type="advance_payout",
                description=f"10% advance for sale #{sale.id} ({sale.brand})",
            )
            db.add(entry)
            entries.append(entry)

        if entries:
            db.commit()
            for e in entries:
                db.refresh(e)

        return entries

    # ── reconciliation ──

    @staticmethod
    def reconcile_sale(db: Session, sale_id: int, new_status: str) -> LedgerEntry:
        """
        admin marks a sale as approved or rejected.

        approved → credit remaining 90% (earning - advance already paid)
        rejected → claw back the advance we already gave the user
        """
        if new_status not in ("approved", "rejected"):
            raise ValueError("status must be 'approved' or 'rejected'")

        sale = db.query(Sale).filter(Sale.id == sale_id).with_for_update().first()
        if not sale:
            raise ValueError(f"sale #{sale_id} not found")
        if sale.status != "pending":
            raise ValueError(f"sale #{sale_id} already reconciled as '{sale.status}'")

        now = datetime.datetime.utcnow()
        sale.status = new_status
        sale.reconciled_at = now

        if new_status == "approved":
            # user gets the rest of their earnings
            remaining = round(sale.earning - sale.advance_paid_amount, 2)
            entry = LedgerEntry(
                user_id=sale.user_id,
                sale_id=sale.id,
                amount=remaining,
                entry_type="final_approval",
                description=f"approved: remaining payout for sale #{sale.id}",
            )
        else:
            # rejected — take back whatever advance we paid
            clawback = -round(sale.advance_paid_amount, 2)
            entry = LedgerEntry(
                user_id=sale.user_id,
                sale_id=sale.id,
                amount=clawback,
                entry_type="rejection_clawback",
                description=f"rejected: clawing back advance for sale #{sale.id}",
            )

        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry

    # ── withdrawals ──

    @staticmethod
    def request_withdrawal(db: Session, user_id: str, amount: float) -> Payout:
        """
        user wants to cash out.
        checks:
          1. do they have enough balance?
          2. have they already withdrawn in the last 24h?
        """
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise ValueError(f"user '{user_id}' not found")

        balance = PayoutService.get_balance(db, user_id)
        if balance < amount:
            raise ValueError(f"insufficient balance — requested ₹{amount}, available ₹{balance}")

        # only block if there's a recent payout that's still pending or already completed.
        # failed/cancelled ones don't count — the user should be able to retry.
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(hours=24)
        recent = db.query(Payout).filter(
            Payout.user_id == user_id,
            Payout.status.in_(["pending", "completed"]),
            Payout.created_at >= cutoff,
        ).first()

        if recent:
            elapsed = datetime.datetime.utcnow() - recent.created_at
            remaining = datetime.timedelta(hours=24) - elapsed
            hrs = remaining.seconds // 3600
            mins = (remaining.seconds % 3600) // 60
            raise ValueError(
                f"withdrawal restricted — one per 24h. try again in {hrs}h {mins}m"
            )

        # create the payout record and immediately debit the ledger
        payout = Payout(user_id=user_id, amount=amount)
        db.add(payout)
        db.flush()  # need the id for the ledger entry

        debit = LedgerEntry(
            user_id=user_id,
            payout_id=payout.id,
            amount=-amount,
            entry_type="withdrawal_debit",
            description=f"withdrawal of ₹{amount} (payout #{payout.id})",
        )
        db.add(debit)
        db.commit()
        db.refresh(payout)
        return payout

    # ── payout status updates (bank callback simulation) ──

    @staticmethod
    def update_payout_status(db: Session, payout_id: int, new_status: str) -> Payout:
        """
        called when a payout succeeds or fails at the payment gateway.

        if it failed/cancelled/rejected → refund the amount back to
        the user's balance so they can try again.
        """
        valid = ("completed", "failed", "cancelled", "rejected")
        if new_status not in valid:
            raise ValueError(f"invalid status, must be one of {valid}")

        payout = db.query(Payout).filter(Payout.id == payout_id).with_for_update().first()
        if not payout:
            raise ValueError(f"payout #{payout_id} not found")
        if payout.status != "pending":
            raise ValueError(f"payout #{payout_id} already resolved as '{payout.status}'")

        payout.status = new_status

        # refund on failure
        if new_status in ("failed", "cancelled", "rejected"):
            refund = LedgerEntry(
                user_id=payout.user_id,
                payout_id=payout.id,
                amount=payout.amount,
                entry_type="withdrawal_refund",
                description=f"refund for {new_status} payout #{payout.id}",
            )
            db.add(refund)

        db.commit()
        db.refresh(payout)
        return payout
