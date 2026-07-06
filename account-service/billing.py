"""Billing core — the second 'landmine' area, done for correctness ("能计即可").

Money is INTEGER minor-units (never float). Every money move is:
  - IDEMPOTENT: carries a client key; a replay returns the cached result and does
    NOT double-count (enforced by the idempotency_keys PRIMARY KEY).
  - DOUBLE-ENTRY: writes two balanced ledger legs (sum of direction*amount == 0)
    in the SAME transaction as the balance update, so the ledger is the source of
    truth and can be reconciled against the cached balance.
Payment-channel webhooks + scheduled reconciliation come later (before charging).
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import func, select

from models import IdempotencyKey, LedgerEntry, UserQuota
from tokens import _now_naive


class BillingError(Exception):
    def __init__(self, message: str, *, code: str = "billing_error"):
        super().__init__(message)
        self.code = code


class InsufficientBalance(BillingError):
    def __init__(self, message: str = "insufficient balance"):
        super().__init__(message, code="insufficient_balance")


class DailyLimitExceeded(BillingError):
    def __init__(self, message: str = "daily limit exceeded"):
        super().__init__(message, code="daily_limit_exceeded")


def _today() -> str:
    return _now_naive().date().isoformat()


async def get_or_create_quota(db, user_id: str) -> UserQuota:
    q = await db.get(UserQuota, user_id)
    if q is None:
        q = UserQuota(user_id=user_id, balance=0, daily_used=0, period_date=_today())
        db.add(q)
        await db.flush()
    return q


async def _replay(db, idem_key: str):
    row = await db.get(IdempotencyKey, idem_key)
    if row is not None and row.status == "succeeded" and row.response:
        return json.loads(row.response)
    return None


async def credit(db, user_id: str, amount: int, *, idem_key: str, reason: str = "topup") -> dict:
    """Add funds/credits. Idempotent on idem_key. topup: debit system:cash, credit user balance."""
    if amount <= 0:
        raise BillingError("amount must be positive")
    cached = await _replay(db, idem_key)
    if cached is not None:
        return {**cached, "replayed": True}

    key = IdempotencyKey(key=idem_key, user_id=user_id, op="credit", amount=amount, status="in_progress")
    db.add(key)
    await db.flush()  # key row must exist before ledger legs reference it (FK)

    q = await get_or_create_quota(db, user_id)
    txn = uuid.uuid4().hex
    db.add(LedgerEntry(txn_id=txn, account="system:cash", direction=1, amount=amount,
                       idempotency_key=idem_key, reason=reason))
    db.add(LedgerEntry(txn_id=txn, account=f"user:{user_id}:balance", direction=-1, amount=amount,
                       idempotency_key=idem_key, reason=reason))
    q.balance += amount
    result = {"txn_id": txn, "op": "credit", "amount": amount, "balance": q.balance}
    key.status = "succeeded"
    key.response = json.dumps(result)
    await db.flush()
    return {**result, "replayed": False}


async def debit(db, user_id: str, amount: int, *, idem_key: str, reason: str = "usage",
                enforce_daily: bool = True) -> dict:
    """Spend funds. Idempotent; atomic check (balance + daily limit) before deducting."""
    if amount <= 0:
        raise BillingError("amount must be positive")
    cached = await _replay(db, idem_key)
    if cached is not None:
        return {**cached, "replayed": True}

    q = await get_or_create_quota(db, user_id)
    today = _today()
    if q.period_date != today:  # daily window rolled over
        q.daily_used = 0
        q.period_date = today

    if q.balance < amount:
        raise InsufficientBalance()  # nothing persisted → caller rolls back → retry allowed
    if enforce_daily and q.daily_limit is not None and q.daily_used + amount > q.daily_limit:
        raise DailyLimitExceeded()

    key = IdempotencyKey(key=idem_key, user_id=user_id, op="debit", amount=amount, status="in_progress")
    db.add(key)
    await db.flush()

    txn = uuid.uuid4().hex
    db.add(LedgerEntry(txn_id=txn, account=f"user:{user_id}:balance", direction=1, amount=amount,
                       idempotency_key=idem_key, reason=reason))
    db.add(LedgerEntry(txn_id=txn, account="system:revenue", direction=-1, amount=amount,
                       idempotency_key=idem_key, reason=reason))
    q.balance -= amount
    q.daily_used += amount
    result = {"txn_id": txn, "op": "debit", "amount": amount, "balance": q.balance, "daily_used": q.daily_used}
    key.status = "succeeded"
    key.response = json.dumps(result)
    await db.flush()
    return {**result, "replayed": False}


async def quota_status(db, user_id: str) -> dict:
    q = await get_or_create_quota(db, user_id)
    used = 0 if q.period_date != _today() else q.daily_used
    return {"balance": q.balance, "daily_limit": q.daily_limit, "daily_used": used, "unit": "minor"}


async def usage_stats(db, user_id: str) -> dict:
    """Lifetime usage derived from the ledger (source of truth).

    A debit (spend) is a leg on the user's balance account with direction=+1 (see
    debit()); count = number of billable API calls, sum = total minor-units spent.
    Credits (direction=-1 on the same account) are excluded."""
    acct = f"user:{user_id}:balance"
    row = (
        await db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(LedgerEntry.amount), 0),
            ).where(LedgerEntry.account == acct, LedgerEntry.direction == 1)
        )
    ).one()
    return {"api_calls": int(row[0] or 0), "tokens_used": int(row[1] or 0), "unit": "minor"}


async def derived_balance(db, user_id: str) -> int:
    """Balance rebuilt from the ledger (source of truth) = credits - debits."""
    s = (
        await db.execute(
            select(func.coalesce(func.sum(LedgerEntry.direction * LedgerEntry.amount), 0))
            .where(LedgerEntry.account == f"user:{user_id}:balance")
        )
    ).scalar()
    return -int(s or 0)


async def reconcile(db, user_id: str | None = None) -> dict:
    """Invariants: the whole ledger sums to 0, and the cached balance == ledger balance."""
    global_sum = (
        await db.execute(select(func.coalesce(func.sum(LedgerEntry.direction * LedgerEntry.amount), 0)))
    ).scalar()
    report = {"global_balanced": int(global_sum or 0) == 0}
    if user_id is not None:
        q = await db.get(UserQuota, user_id)
        cached = q.balance if q else 0
        ledger = await derived_balance(db, user_id)
        report.update({"user_id": user_id, "cached_balance": cached,
                       "ledger_balance": ledger, "matches": cached == ledger})
    return report
