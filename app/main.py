import os
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from typing import List, Optional

from app.database import get_db, engine, Base
from app.models import User, Sale, Payout, LedgerEntry
from app.schemas import (
    UserCreate, UserResponse,
    SaleCreate, SaleResponse,
    ReconcileRequest, LedgerEntryResponse,
    WithdrawalRequest, PayoutResponse,
    PayoutStatusUpdate, DashboardResponse,
)
from app.services import PayoutService

# create all tables on startup (fine for sqlite, wouldn't do this with alembic)
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="User Payout Management System",
    description="LLD implementation for affiliate sale payouts — advance payouts, "
                "reconciliation, withdrawals, and failed payout recovery.",
    version="1.0.0",
)

# serve static assets (css, js)
STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Users ──

@app.post("/users", response_model=UserResponse, status_code=201, tags=["Users"])
def create_user(body: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.id == body.id).first():
        raise HTTPException(400, f"user '{body.id}' already exists")

    user = PayoutService.create_user(db, body.id, body.name)
    return user


@app.get("/users/{user_id}", response_model=UserResponse, tags=["Users"])
def get_user(user_id: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, f"user '{user_id}' not found")

    balance = PayoutService.get_balance(db, user_id)
    return UserResponse(
        id=user.id, name=user.name,
        created_at=user.created_at,
        withdrawable_balance=balance,
    )


# ── Sales ──

@app.post("/sales", response_model=SaleResponse, status_code=201, tags=["Sales"])
def create_sale(body: SaleCreate, db: Session = Depends(get_db)):
    try:
        return PayoutService.create_sale(db, body.user_id, body.brand, body.earning)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/sales", response_model=List[SaleResponse], tags=["Sales"])
def list_sales(
    user_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """list sales, optionally filtered by user and/or status"""
    q = db.query(Sale)
    if user_id:
        q = q.filter(Sale.user_id == user_id)
    if status:
        q = q.filter(Sale.status == status)
    return q.order_by(Sale.created_at.desc()).all()


# ── Advance Payouts ──

@app.post("/advance-payouts", response_model=List[LedgerEntryResponse], tags=["Advance Payouts"])
def run_advance_payouts(
    user_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    trigger the advance payout job.
    processes 10% advance for all eligible pending sales.
    safe to call repeatedly — already-processed sales are skipped.
    """
    entries = PayoutService.process_advance_payouts(db, user_id)
    return entries


# ── Reconciliation ──

@app.post("/reconcile", response_model=List[LedgerEntryResponse], tags=["Reconciliation"])
def reconcile_sales(body: ReconcileRequest, db: Session = Depends(get_db)):
    """
    admin reconciles sales — marks each as approved or rejected.
    returns the ledger entries created for each reconciliation.
    """
    results = []
    for item in body.sales:
        try:
            entry = PayoutService.reconcile_sale(db, item.sale_id, item.status)
            results.append(entry)
        except ValueError as e:
            raise HTTPException(400, f"sale #{item.sale_id}: {e}")
    return results


# ── Withdrawals ──

@app.post("/withdrawals", response_model=PayoutResponse, status_code=201, tags=["Withdrawals"])
def request_withdrawal(body: WithdrawalRequest, db: Session = Depends(get_db)):
    try:
        return PayoutService.request_withdrawal(db, body.user_id, body.amount)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/payouts/{payout_id}/status", response_model=PayoutResponse, tags=["Withdrawals"])
def update_payout_status(payout_id: int, body: PayoutStatusUpdate, db: Session = Depends(get_db)):
    """
    simulate a bank/gateway callback.
    if the payout failed, the amount gets refunded to the user's balance.
    """
    try:
        return PayoutService.update_payout_status(db, payout_id, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ── Ledger ──

@app.get("/ledger/{user_id}", response_model=List[LedgerEntryResponse], tags=["Ledger"])
def get_user_ledger(user_id: str, db: Session = Depends(get_db)):
    entries = db.query(LedgerEntry) \
                .filter(LedgerEntry.user_id == user_id) \
                .order_by(LedgerEntry.created_at.desc()) \
                .all()
    return entries


# ── Dashboard ──

@app.get("/dashboard/{user_id}", response_model=DashboardResponse, tags=["Dashboard"])
def get_dashboard(user_id: str, db: Session = Depends(get_db)):
    """aggregated view — everything about a user in one call"""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, f"user '{user_id}' not found")

    return DashboardResponse(
        user_id=user.id,
        name=user.name,
        withdrawable_balance=PayoutService.get_balance(db, user_id),
        total_pending_earnings=PayoutService.get_pending_earnings(db, user_id),
        total_advance_paid=PayoutService.get_total_advance_paid(db, user_id),
        sales=db.query(Sale).filter(Sale.user_id == user_id).order_by(Sale.created_at.desc()).all(),
        payouts=db.query(Payout).filter(Payout.user_id == user_id).order_by(Payout.created_at.desc()).all(),
        ledger=db.query(LedgerEntry).filter(LedgerEntry.user_id == user_id).order_by(LedgerEntry.created_at.desc()).all(),
    )


# ── serve the dashboard ──

@app.get("/", include_in_schema=False)
def serve_dashboard():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

