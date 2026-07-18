from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


# ── Users ──

class UserCreate(BaseModel):
    id: str
    name: str

class UserResponse(BaseModel):
    id: str
    name: str
    created_at: datetime
    withdrawable_balance: float = 0.0

    class Config:
        from_attributes = True


# ── Sales ──

class SaleCreate(BaseModel):
    user_id: str
    brand: str
    earning: float = Field(gt=0)

class SaleResponse(BaseModel):
    id: int
    user_id: str
    brand: str
    status: str
    earning: float
    advance_paid_amount: float
    advance_paid_at: Optional[datetime] = None
    reconciled_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ── Reconciliation ──

class ReconcileItem(BaseModel):
    sale_id: int
    status: str = Field(pattern="^(approved|rejected)$")

class ReconcileRequest(BaseModel):
    sales: List[ReconcileItem]


# ── Withdrawals / Payouts ──

class WithdrawalRequest(BaseModel):
    user_id: str
    amount: float = Field(gt=0)

class PayoutResponse(BaseModel):
    id: int
    user_id: str
    amount: float
    status: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class PayoutStatusUpdate(BaseModel):
    status: str = Field(pattern="^(completed|failed|cancelled|rejected)$")


# ── Ledger ──

class LedgerEntryResponse(BaseModel):
    id: int
    user_id: str
    sale_id: Optional[int] = None
    payout_id: Optional[int] = None
    amount: float
    entry_type: str
    description: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ── Dashboard (aggregated view) ──

class DashboardResponse(BaseModel):
    user_id: str
    name: str
    withdrawable_balance: float
    total_pending_earnings: float
    total_advance_paid: float
    sales: List[SaleResponse]
    payouts: List[PayoutResponse]
    ledger: List[LedgerEntryResponse]
