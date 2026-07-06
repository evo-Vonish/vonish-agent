"""Reaper — reclaim abandoned two-stage-registration state.

The claim flow creates a 'claiming' user + a short-TTL claim token at Stage 1. If the
user never completes Stage 2, that shell + token would linger forever, and an invite
seat burned at Stage 1 would stay spent. This idempotent sweep:

  1. For each EXPIRED, UNUSED account_claim token: refund the burned invite seat (if any)
     BEFORE deleting the 'claiming' user (whose delete cascades the token away).
  2. Housekeeping: delete expired NON-claim verification tokens + expired auth codes.
  3. Belt-and-suspenders: delete 'claiming' users that have no account_claim token left.

It NEVER touches 'pending_review' accounts — D2 says those await manual review with no
auto-delete. Runs on startup + every CONFIG.reaper_interval_seconds (single SQLite
writer; batched to avoid long write locks). Safe to run any number of times.
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import delete, exists, select, update

from config import CONFIG
from db import SessionLocal
from models import Application, AuthorizationCode, InviteCode, User, VerificationToken
from tokens import CLAIM_PURPOSE, _now_naive

_BATCH = 500


async def sweep(db) -> dict:
    """One idempotent pass. Commits once. Returns a small stats dict."""
    now = _now_naive()
    refunded = 0
    deleted_users = 0

    # 1. expired, unused claim tokens -> refund seat + delete the claiming shell
    expired_claims = (
        await db.execute(
            select(VerificationToken)
            .where(
                VerificationToken.purpose == CLAIM_PURPOSE,
                VerificationToken.used_at.is_(None),
                VerificationToken.expires_at <= now,
            )
            .limit(_BATCH)
        )
    ).scalars().all()
    for tok in expired_claims:
        # RACE-SAFE reclaim: only proceed if WE win a guarded delete of THIS exact token
        # (used_at IS NULL AND expired) — mirrors consume_claim_token's rowcount==1 gate, so
        # a token consumed by an in-flight activation right at the expiry boundary is left
        # to that winner and never has its user yanked out from under it.
        res = await db.execute(
            delete(VerificationToken).where(
                VerificationToken.token_hash == tok.token_hash,
                VerificationToken.used_at.is_(None),
                VerificationToken.expires_at <= now,
            )
        )
        if (res.rowcount or 0) != 1:
            continue  # activation (or another sweep) consumed/removed it first
        if tok.invite_code:
            r2 = await db.execute(
                update(InviteCode)
                .where(InviteCode.code == tok.invite_code, InviteCode.uses > 0)
                .values(uses=InviteCode.uses - 1)
            )
            refunded += r2.rowcount or 0
        user = await db.get(User, tok.user_id)
        if user is not None and user.status == "claiming":
            # An application-channel shell has a pending Application. Its user_id FK is
            # ondelete=SET NULL, so deleting the user would leave a PHANTOM 'pending' row
            # that never clears — polluting the review queue and permanently counting
            # against pending_outstanding_max (DoS the apply channel). Move it to a terminal
            # 'abandoned' state BEFORE the delete so the row survives as audit but stops
            # counting.
            await db.execute(
                update(Application)
                .where(Application.user_id == user.id, Application.status == "pending")
                .values(status="abandoned", reviewed_at=now, reviewer="reaper",
                        decision_note="claim expired unclaimed")
            )
            await db.delete(user)  # cascades any remaining child rows
            deleted_users += 1

    # 2. housekeeping: expired non-claim verification tokens + expired auth codes
    exp_vt = await db.execute(
        delete(VerificationToken).where(
            VerificationToken.purpose != CLAIM_PURPOSE,
            VerificationToken.expires_at <= now,
        )
    )
    exp_ac = await db.execute(
        delete(AuthorizationCode).where(AuthorizationCode.expires_at <= now)
    )

    # 3. belt-and-suspenders: 'claiming' users with no account_claim token left at all
    orphan_ids = (
        await db.execute(
            select(User.id)
            .where(
                User.status == "claiming",
                ~exists().where(
                    VerificationToken.user_id == User.id,
                    VerificationToken.purpose == CLAIM_PURPOSE,
                ),
            )
            .limit(_BATCH)
        )
    ).scalars().all()
    for uid in orphan_ids:
        user = await db.get(User, uid)
        if user is not None:
            await db.execute(
                update(Application)
                .where(Application.user_id == uid, Application.status == "pending")
                .values(status="abandoned", reviewed_at=now, reviewer="reaper",
                        decision_note="claiming shell reaped")
            )
            await db.delete(user)
            deleted_users += 1

    await db.commit()
    return {
        "refunded_invites": refunded,
        "deleted_claiming_users": deleted_users,
        "expired_tokens": int(exp_vt.rowcount or 0),
        "expired_auth_codes": int(exp_ac.rowcount or 0),
    }


async def run_periodic() -> None:
    """Sweep on startup, then every CONFIG.reaper_interval_seconds. Cancelled on shutdown."""
    while True:
        try:
            async with SessionLocal() as db:
                await sweep(db)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a failed sweep must never crash the service
            print(f"[reaper] sweep failed: {exc}", file=sys.stderr)
        await asyncio.sleep(max(60, int(CONFIG.reaper_interval_seconds)))
