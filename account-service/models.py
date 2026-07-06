"""account-service data model (SQLite via SQLAlchemy 2.0).

First block = the account core: users, invite codes, refresh-token families,
verification/reset tokens, audit log. Billing tables (quota / ledger /
idempotency) land in the Stage-1 block. Every child row has a foreign key so the
DB (with foreign_keys=ON) refuses orphans; every user-owned table will carry the
owner id so the app layer can isolate tenants.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    # naive UTC — SQLite has no timezone; keeping every timestamp naive-UTC avoids
    # aware/naive comparison bugs when values round-trip through the DB.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    # username/email/password are all optional: a user may register via the
    # website and get a token first, then set a username + password later.
    username: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)  # Argon2id, later
    # status vocabulary:
    #   claiming       - pre-activation nascent row (username/email/password all NULL);
    #                    exists only to anchor a claim token's FK; cannot log in / get a
    #                    token; its only affordance is completing Stage 2 (POST /web/claim).
    #   active         - fully usable (invite channel after claim, or admin-approved application).
    #   pending_review - application-channel account, usable-but-bounded, awaiting manual review.
    #   disabled       - banned / hard lockout.
    status: Mapped[str] = mapped_column(String(16), default="active")
    role: Mapped[str] = mapped_column(String(16), default="user")  # user | admin

    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    otp_secret: Mapped[str | None] = mapped_column(Text, nullable=True)  # encrypted, when MFA on

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class InviteCode(Base):
    __tablename__ = "invite_codes"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)  # secrets.token_urlsafe(12)
    created_by: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    max_uses: Mapped[int] = mapped_column(Integer, default=1)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    family_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # rotation lineage
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)  # sha256(opaque)
    device_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by: Mapped[str | None] = mapped_column(String(32), nullable=True)  # successor after rotation

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


class VerificationToken(Base):
    __tablename__ = "verification_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256(opaque)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)  # email_verify | password_reset | account_claim
    # For account_claim tokens minted via the INVITE channel: the invite code whose seat
    # was burned, so the reaper can refund it if the token expires unclaimed. NULL for
    # application-channel and non-claim tokens. SET NULL if the invite row is deleted.
    invite_code: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("invite_codes.code", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True  # indexed for the reaper sweep
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    event: Mapped[str] = mapped_column(String(64), nullable=False)  # login.ok, login.fail, token.reuse...
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Application(Base):
    """Application-channel intake: a manual-review queue row.

    Created (status='pending') when a user registers via the application form instead
    of an invite code. The linked user is usable-but-bounded (User.status='pending_review')
    until an admin approves (-> user active, permanent) or rejects (-> user hard-deleted).
    user_id is ondelete=SET NULL so this record SURVIVES a reject as the permanent audit
    trail even after the user row is cascade-deleted.
    """

    __tablename__ = "applications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # the four applicant-authored free-text fields (attacker-controlled -> render via textContent only)
    who_are_you: Mapped[str | None] = mapped_column(Text, nullable=True)
    relationship_to_developer: Mapped[str | None] = mapped_column(Text, nullable=True)
    how_did_you_hear: Mapped[str | None] = mapped_column(Text, nullable=True)
    other: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending | approved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewer: Mapped[str | None] = mapped_column(String(64), nullable=True)  # admin session marker
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuthorizationCode(Base):
    """One-time PKCE authorization code (browser -> desktop client login)."""

    __tablename__ = "authorization_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256(opaque code)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_challenge: Mapped[str] = mapped_column(String(128), nullable=False)  # PKCE challenge
    challenge_method: Mapped[str] = mapped_column(String(8), default="S256")  # S256 | plain
    redirect_uri: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scope: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ── billing (integer minor-units; idempotency + double-entry ledger) ─────────
class UserQuota(Base):
    __tablename__ = "user_quota"

    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    balance: Mapped[int] = mapped_column(Integer, default=0)  # minor units (cents / tokens)
    daily_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_used: Mapped[int] = mapped_column(Integer, default=0)
    period_date: Mapped[str | None] = mapped_column(String(10), nullable=True)  # YYYY-MM-DD
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)  # client-supplied unique key
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    op: Mapped[str] = mapped_column(String(16))  # credit | debit
    amount: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="in_progress")  # in_progress | succeeded
    response: Mapped[str | None] = mapped_column(Text, nullable=True)  # cached JSON result (for replay)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    txn_id: Mapped[str] = mapped_column(String(32), index=True)  # groups the balanced legs
    account: Mapped[str] = mapped_column(String(80), index=True)  # user:{id}:balance | system:cash | system:revenue
    direction: Mapped[int] = mapped_column(Integer)  # +1 debit, -1 credit; every txn sums to 0
    amount: Mapped[int] = mapped_column(Integer)  # minor units, always >= 0
    idempotency_key: Mapped[str | None] = mapped_column(
        String(80), ForeignKey("idempotency_keys.key", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ServiceFlag(Base):
    """Admin-controlled service toggles (key -> value string). Enforced across the
    service: registration_enabled / login_enabled / api_service_enabled /
    maintenance_mode ("true"/"false"). Missing key falls back to a code default.
    """

    __tablename__ = "service_flags"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
