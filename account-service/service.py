"""Account business logic: invite-gated registration + login with lockout.

Login always returns a GENERIC error (no account enumeration) and burns a dummy
hash when the user is missing so timing doesn't leak existence either.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

import billing
import tokens
from config import CONFIG
from models import Application, AuditLog, InviteCode, User, UserQuota
from security import hash_password, lockout_seconds, needs_rehash, verify_password
from tokens import _now_naive

GENERIC_LOGIN_ERROR = "Login failed; invalid user id / email or password"
# One hash computed at import to make the user-missing path take similar time.
_DUMMY_HASH = hash_password("timing-guard-not-a-real-password")


class AuthError(Exception):
    def __init__(self, message: str, *, code: str = "auth_error"):
        super().__init__(message)
        self.code = code


async def consume_invite(db, code: str) -> InviteCode:
    now = _now_naive()
    row = (await db.execute(select(InviteCode).where(InviteCode.code == code))).scalar_one_or_none()
    if row is None or row.uses >= row.max_uses or (row.expires_at is not None and row.expires_at <= now):
        raise AuthError("invalid or exhausted invite code", code="invite_invalid")
    row.uses += 1
    await db.flush()
    return row


async def register_user(db, *, invite_code: str, username: str | None = None,
                        email: str | None = None, password: str | None = None) -> User:
    await consume_invite(db, invite_code)
    if username and (await db.execute(select(User.id).where(User.username == username))).first():
        raise AuthError("username already taken", code="username_taken")
    if email and (await db.execute(select(User.id).where(User.email == email))).first():
        raise AuthError("email already registered", code="email_taken")
    user = User(
        username=username,
        email=email,
        password_hash=hash_password(password) if password else None,
    )
    db.add(user)
    await db.flush()
    db.add(AuditLog(user_id=user.id, event="register.ok"))
    return user


async def register_user_no_invite(db, *, username: str | None = None,
                                  email: str | None = None, password: str | None = None) -> User:
    """Register WITHOUT an invite code (admin bypass command). Same uniqueness
    checks as register_user; audited as register.bypass."""
    if username and (await db.execute(select(User.id).where(User.username == username))).first():
        raise AuthError("username already taken", code="username_taken")
    if email and (await db.execute(select(User.id).where(User.email == email))).first():
        raise AuthError("email already registered", code="email_taken")
    user = User(
        username=username,
        email=email,
        password_hash=hash_password(password) if password else None,
    )
    db.add(user)
    await db.flush()
    db.add(AuditLog(user_id=user.id, event="register.bypass"))
    return user


# ── two-stage registration: Stage 1 issues a claim token, Stage 2 activates ──────

async def register_invite_claim(db, *, invite_code: str) -> tuple[User, str]:
    """INVITE channel, Stage 1: consume the invite, create a 'claiming' user, mint a
    claim token. No username/email/password here — those are set at Stage 2. Returns
    (user, raw_claim_token). Raises AuthError('invite_invalid') on a bad/exhausted invite."""
    await consume_invite(db, invite_code)  # atomic uses < max_uses; raises on failure
    user = User(status="claiming")
    db.add(user)
    await db.flush()
    raw = await tokens.issue_claim_token(db, user.id, invite_code=invite_code)
    db.add(AuditLog(user_id=user.id, event="register.invite.claiming"))
    await db.flush()
    return user, raw


async def submit_application(
    db, *, who_are_you: str | None, relationship_to_developer: str | None,
    how_did_you_hear: str | None, other: str | None,
) -> tuple[User, str]:
    """APPLICATION channel, Stage 1: create a 'claiming' user, queue a pending application,
    mint a claim token (no invite spent). Returns (user, raw_claim_token). The account
    becomes 'pending_review' (usable-but-bounded) once the token is claimed at Stage 2."""
    user = User(status="claiming")
    db.add(user)
    await db.flush()
    db.add(Application(
        user_id=user.id,
        who_are_you=who_are_you,
        relationship_to_developer=relationship_to_developer,
        how_did_you_hear=how_did_you_hear,
        other=other,
        status="pending",
    ))
    raw = await tokens.issue_claim_token(db, user.id, invite_code=None)
    db.add(AuditLog(user_id=user.id, event="application.submit"))
    await db.flush()
    return user, raw


async def count_outstanding_applications(db) -> int:
    """Application-channel accounts not yet reviewed (claiming shells + pending_review).

    Used to enforce a global ceiling on /web/apply so an unreviewed backlog can't grow
    without bound (D2 = no auto-delete). Counts users linked to a pending application."""
    stmt = (
        select(func.count())
        .select_from(Application)
        .where(Application.status == "pending")
    )
    return int((await db.execute(stmt)).scalar() or 0)


async def activate_claim(db, *, raw_token: str, username: str, password: str) -> User:
    """Stage 2: atomically consume the claim token and activate the account.

    The claim token consume (guarded UPDATE, rowcount==1) + username/password write +
    status promotion all happen in ONE transaction the caller commits. On a recoverable
    failure (username taken) the caller ROLLS BACK, which UNDOES the used_at flip too, so
    the token stays live and the user can retry. The target user is derived SOLELY from
    the consumed token — never from client input.

    Promotion: application-channel token (has a pending application row) -> 'pending_review'
    (usable-but-bounded: starter quota, balance 0, never auto-credited); otherwise (invite
    channel) -> 'active'. Raises AuthError('claim_invalid') for any failure (generic)."""
    try:
        user_id, _invite_code = await tokens.consume_claim_token(db, raw_token)
    except tokens.TokenError:
        raise AuthError("could not complete setup", code="claim_invalid")

    user = await db.get(User, user_id)
    if user is None or user.password_hash:  # already claimed / gone -> generic
        raise AuthError("could not complete setup", code="claim_invalid")

    is_application = await tokens.has_pending_application(db, user_id)
    user.username = username
    user.password_hash = hash_password(password)
    user.status = "pending_review" if is_application else "active"
    if is_application:
        quota = await billing.get_or_create_quota(db, user_id)  # balance 0
        quota.daily_limit = CONFIG.pending_starter_daily_limit  # bounded; never auto-credited
    try:
        await db.flush()  # username UNIQUE enforced here
    except IntegrityError:
        # caller rolls back -> the used_at flip is undone -> token still live for retry
        raise AuthError("could not complete setup", code="claim_invalid")
    db.add(AuditLog(user_id=user_id, event="claim.pending" if is_application else "claim.ok"))
    await db.flush()
    return user


async def authenticate(db, identifier: str, password: str) -> User:
    now = _now_naive()
    user = (
        await db.execute(select(User).where((User.username == identifier) | (User.email == identifier)))
    ).scalar_one_or_none()

    if user is None:
        verify_password(password, _DUMMY_HASH)  # constant-ish timing; result ignored
        raise AuthError(GENERIC_LOGIN_ERROR, code="invalid_credentials")

    if user.locked_until is not None and user.locked_until > now:
        raise AuthError("account temporarily locked; try again shortly", code="locked")

    # Check the password FIRST so a wrong password always yields the same generic
    # error (no account enumeration). Only reveal the ban to someone who proved
    # they own the account by supplying the correct password.
    if not verify_password(password, user.password_hash):
        user.failed_login_count += 1
        delay = lockout_seconds(user.failed_login_count)
        if delay:
            user.locked_until = now + timedelta(seconds=delay)
        db.add(AuditLog(user_id=user.id, event="login.fail"))
        await db.flush()
        raise AuthError(GENERIC_LOGIN_ERROR, code="invalid_credentials")

    # Only 'disabled' blocks login. 'pending_review' is usable-but-bounded (may log in).
    # 'claiming' has no password_hash so it already failed verify_password above. Keeping
    # this a disabled-only check avoids making pending_review observably different at login.
    if user.status == "disabled":
        db.add(AuditLog(user_id=user.id, event="login.disabled"))
        await db.flush()
        raise AuthError("this account has been disabled", code="account_disabled")

    # success
    user.failed_login_count = 0
    user.locked_until = None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    db.add(AuditLog(user_id=user.id, event="login.ok"))
    await db.flush()
    return user
