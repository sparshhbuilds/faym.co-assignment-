import datetime
from sqlalchemy import Column, String, Integer, Float, DateTime, ForeignKey, Index
from sqlalchemy.orm import relationship
from app.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    sales = relationship("Sale", back_populates="user")
    payouts = relationship("Payout", back_populates="user")
    ledger_entries = relationship("LedgerEntry", back_populates="user")


class Sale(Base):
    """
    each affiliate sale starts as 'pending'.
    advance_paid_amount tracks the 10% we already gave the user,
    so we never pay them twice even if the cron job runs again.
    """
    __tablename__ = "sales"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    brand = Column(String, nullable=False)
    status = Column(String, default="pending")  # pending | approved | rejected
    earning = Column(Float, nullable=False)
    advance_paid_amount = Column(Float, default=0.0)
    advance_paid_at = Column(DateTime, nullable=True)
    reconciled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User", back_populates="sales")
    ledger_entries = relationship("LedgerEntry", back_populates="sale")

    # composite index — speeds up filtering by (user, status) for advance payout queries
    __table_args__ = (
        Index("idx_sale_user_status", "user_id", "status"),
    )


class Payout(Base):
    """
    represents a withdrawal request.
    starts as 'pending', then moves to completed/failed/cancelled/rejected.
    """
    __tablename__ = "payouts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    amount = Column(Float, nullable=False)
    status = Column(String, default="pending")  # pending | completed | failed | cancelled | rejected
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    user = relationship("User", back_populates="payouts")
    ledger_entries = relationship("LedgerEntry", back_populates="payout")

    # helps enforce the 24h withdrawal window check
    __table_args__ = (
        Index("idx_payout_user_time", "user_id", "created_at"),
    )


class LedgerEntry(Base):
    """
    immutable log of every money movement.
    +ve amount = credit (money in), -ve = debit (money out).

    this is the single source of truth for balance.
    balance = SUM(amount) WHERE user_id = ?
    """
    __tablename__ = "ledger_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    sale_id = Column(Integer, ForeignKey("sales.id"), nullable=True)
    payout_id = Column(Integer, ForeignKey("payouts.id"), nullable=True)
    amount = Column(Float, nullable=False)
    # types: advance_payout, final_approval, rejection_clawback, withdrawal_debit, withdrawal_refund
    entry_type = Column(String, nullable=False)
    description = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User", back_populates="ledger_entries")
    sale = relationship("Sale", back_populates="ledger_entries")
    payout = relationship("Payout", back_populates="ledger_entries")

    __table_args__ = (
        Index("idx_ledger_user", "user_id"),
    )
