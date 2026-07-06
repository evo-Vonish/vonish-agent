"""Two-layer tokens — the deepest 'landmine' area.

- Access token: short-lived JWT (HS256, shared SECRET_KEY) — validated locally,
  no DB hit. Used to call account-service's own API.
- Gateway token: short-lived JWT with aud=vonish-gateway — what the client sends
  to the gateway for LLM calls (the gateway verifies it).
- Refresh token: long-lived OPAQUE random string, only its sha256 stored in the
  DB, so it is revocable. Rotated on every use; a replayed (already-rotated)
  token is a theft signal that revokes the WHOLE family.

Two clocks: each refresh token has an idle expiry (refresh_ttl_days) reset on
rotation, plus a hard family cap (refresh_absolute_days) so a refreshed session
can't become an immortal credential.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from jose import jwt
from sqlalchemy import delete, func, select, update

from config import CONFIG
from models import Application, AuthorizationCode, RefreshToken, User, VerificationToken


class TokenError(Exception):
    """Generic invalid-token error."""


class TokenExpired(TokenError):
    """Token (or its family) is past its lifetime."""


class TokenReuse(TokenError):
    """A rotated/revoked refresh token was replayed — theft signal; family revoked."""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _epoch() -> int:
    return int(datetime.now(timezone.utc).timestamp())


# ---------------------------------------------------------------------------
# JWT access / gateway tokens (epoch claims → unambiguous, tz-safe)
# ---------------------------------------------------------------------------
def sign_access_token(user_id: str, *, scope: list[str] | None = None, extra: dict | None = None) -> str:
    iat = _epoch()
    payload = {
        "sub": user_id,
        "iss": CONFIG.token_issuer,
        "iat": iat,
        "exp": iat + CONFIG.access_ttl_minutes * 60,
        "jti": secrets.token_hex(8),
        "scope": scope or [],
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, CONFIG.secret_key, algorithm=CONFIG.jwt_alg)


def sign_gateway_token(user_id: str, *, ttl_minutes: int | None = None, tier: str | None = None) -> str:
    """The token the client sends to the gateway (aud=vonish-gateway).

    ttl_minutes/tier let the caller shorten the lifetime and tag the tier for a
    usable-but-bounded (pending_review) account — see sign_gateway_token_for_user.
    """
    iat = _epoch()
    payload = {
        "sub": user_id,
        "aud": CONFIG.gateway_audience,
        "scope": "llm",
        "iss": CONFIG.token_issuer,
        "iat": iat,
        "exp": iat + (ttl_minutes if ttl_minutes is not None else CONFIG.gateway_token_ttl_minutes) * 60,
    }
    if tier:
        payload["tier"] = tier
    return jwt.encode(payload, CONFIG.secret_key, algorithm=CONFIG.jwt_alg)


class AccountNotEligible(TokenError):
    """The account may not be vended a gateway token in its current status."""


async def sign_gateway_token_for_user(db, user_id: str) -> str:
    """Status-aware gateway-token issuance — the core spend bound for pending_review.

    Re-reads User.status at issuance time:
      - active         -> normal TTL.
      - pending_review -> SHORT TTL + tier='pending' so the gateway can rate-limit and
                          reject-to-lockout latency is bounded by that TTL. Spend is
                          further capped by the account's starter quota (created at
                          activation with balance=0, never auto-credited).
      - claiming / disabled / missing -> refused (AccountNotEligible).

    NOTE: no user-facing gateway-token endpoint exists yet (only the admin balance peek
    signs 'admin'), so this is the DESIGNATED issuer for when one is added — route it
    through here (never bare sign_gateway_token) to keep the status re-read. Until then,
    the pending_review spend bound rests solely on the starter daily_limit set at
    activation, NOT on the gateway TTL half (which only takes effect once this is wired).
    """
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or user.status in ("claiming", "disabled"):
        raise AccountNotEligible("account is not eligible for a gateway token")
    if user.status == "pending_review":
        return sign_gateway_token(
            user_id, ttl_minutes=CONFIG.pending_gateway_ttl_minutes, tier="pending"
        )
    return sign_gateway_token(user_id)


def sign_web_session(user_id: str) -> str:
    """Longer-lived token for the browser session cookie (httpOnly)."""
    iat = _epoch()
    payload = {
        "sub": user_id, "iss": CONFIG.token_issuer, "typ": "web",
        "iat": iat, "exp": iat + CONFIG.web_session_hours * 3600, "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, CONFIG.secret_key, algorithm=CONFIG.jwt_alg)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(
            token, CONFIG.secret_key, algorithms=[CONFIG.jwt_alg], options={"verify_aud": False}
        )
    except Exception as exc:  # jose.JWTError etc.
        raise TokenError(f"invalid access token: {exc}")


# ---------------------------------------------------------------------------
# opaque refresh tokens: issue / rotate (+ reuse detection) / revoke
# ---------------------------------------------------------------------------
async def issue_refresh_token(db, user_id: str, *, device_label: str | None = None,
                              family_id: str | None = None) -> str:
    """Create a refresh token; return the raw value ONCE (only its hash is stored)."""
    raw = secrets.token_urlsafe(32)
    row = RefreshToken(
        user_id=user_id,
        family_id=family_id or secrets.token_hex(16),
        token_hash=_sha256(raw),
        device_label=device_label,
        expires_at=_now_naive() + timedelta(days=CONFIG.refresh_ttl_days),
    )
    db.add(row)
    await db.flush()
    return raw


async def rotate_refresh_token(db, raw: str) -> tuple[str, str]:
    """Verify + rotate a refresh token. Returns (new_raw, user_id).

    Reuse of an already-rotated token revokes the entire family (TokenReuse).
    """
    now = _now_naive()
    row = (
        await db.execute(select(RefreshToken).where(RefreshToken.token_hash == _sha256(raw)))
    ).scalar_one_or_none()

    if row is None:
        raise TokenError("unknown refresh token")

    if row.revoked_at is not None:
        # A revoked (already-rotated) token is being replayed → theft. Kill the family.
        await revoke_family(db, row.family_id)
        raise TokenReuse("refresh token reuse detected; family revoked")

    if row.expires_at <= now:
        raise TokenExpired("refresh token expired (idle)")

    # hard family lifetime cap (absolute clock)
    earliest = (
        await db.execute(select(func.min(RefreshToken.issued_at)).where(RefreshToken.family_id == row.family_id))
    ).scalar()
    if earliest is not None and earliest + timedelta(days=CONFIG.refresh_absolute_days) <= now:
        await revoke_family(db, row.family_id)
        raise TokenExpired("refresh token family exceeded absolute lifetime")

    # rotate: mint successor in the same family, then revoke the presented token
    new_raw = secrets.token_urlsafe(32)
    successor = RefreshToken(
        user_id=row.user_id,
        family_id=row.family_id,
        token_hash=_sha256(new_raw),
        device_label=row.device_label,
        expires_at=now + timedelta(days=CONFIG.refresh_ttl_days),
    )
    db.add(successor)
    await db.flush()
    row.revoked_at = now
    row.replaced_by = successor.id
    await db.flush()
    return new_raw, row.user_id


async def revoke_family(db, family_id: str) -> int:
    result = await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now_naive())
    )
    return result.rowcount or 0


async def revoke_all_for_user(db, user_id: str) -> int:
    """Log out all devices."""
    result = await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now_naive())
    )
    return result.rowcount or 0


async def revoke_one(db, raw: str) -> bool:
    """Log out this device."""
    result = await db.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == _sha256(raw), RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now_naive())
    )
    return bool(result.rowcount)


# ---------------------------------------------------------------------------
# PKCE authorization codes (browser -> desktop client login)
# ---------------------------------------------------------------------------
def _b64url_sha256(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def verify_pkce(verifier: str, challenge: str, method: str = "S256") -> bool:
    """S256: base64url(sha256(verifier)) == challenge. Constant-time compare."""
    if method == "plain":
        return secrets.compare_digest(verifier, challenge)
    return secrets.compare_digest(_b64url_sha256(verifier), challenge)


async def issue_auth_code(db, user_id: str, code_challenge: str, *, method: str = "S256",
                          redirect_uri: str | None = None, scope: str | None = None) -> str:
    """Mint a one-time PKCE authorization code bound to the challenge; return raw code."""
    raw = secrets.token_urlsafe(32)
    row = AuthorizationCode(
        code_hash=_sha256(raw),
        user_id=user_id,
        code_challenge=code_challenge,
        challenge_method=method,
        redirect_uri=redirect_uri,
        scope=scope,
        expires_at=_now_naive() + timedelta(seconds=CONFIG.auth_code_ttl_seconds),
    )
    db.add(row)
    await db.flush()
    return raw


async def exchange_auth_code(db, code: str, verifier: str, *, redirect_uri: str | None = None) -> str:
    """Verify a code + PKCE verifier, mark it used, return the user_id. One-time only."""
    now = _now_naive()
    row = (
        await db.execute(select(AuthorizationCode).where(AuthorizationCode.code_hash == _sha256(code)))
    ).scalar_one_or_none()
    if row is None:
        raise TokenError("invalid authorization code")
    if row.used_at is not None:
        raise TokenReuse("authorization code already used")
    if row.expires_at <= now:
        raise TokenExpired("authorization code expired")
    if row.redirect_uri and redirect_uri and row.redirect_uri != redirect_uri:
        raise TokenError("redirect_uri mismatch")
    if not verify_pkce(verifier, row.code_challenge, row.challenge_method):
        raise TokenError("PKCE verification failed")
    row.used_at = now  # single-use
    await db.flush()
    return row.user_id


# ---------------------------------------------------------------------------
# account claim tokens (two-stage registration: get token first, set creds later)
# ---------------------------------------------------------------------------
CLAIM_PURPOSE = "account_claim"


async def issue_claim_token(db, user_id: str, *, invite_code: str | None = None) -> str:
    """Mint a one-time claim token for a nascent ('claiming') user; return raw ONCE.

    Only the sha256 is stored. Enforces ONE live claim token per user by deleting any
    prior unused account_claim token for that user first (so a user can't hold several
    tokens pointing at different claiming users and activate multiple accounts).
    invite_code is recorded ONLY for the invite channel, so the reaper can refund the
    burned seat if the token expires unclaimed.
    """
    await db.execute(
        delete(VerificationToken).where(
            VerificationToken.user_id == user_id,
            VerificationToken.purpose == CLAIM_PURPOSE,
            VerificationToken.used_at.is_(None),
        )
    )
    raw = secrets.token_urlsafe(32)
    db.add(
        VerificationToken(
            token_hash=_sha256(raw),
            user_id=user_id,
            purpose=CLAIM_PURPOSE,
            invite_code=invite_code,
            expires_at=_now_naive() + timedelta(minutes=CONFIG.claim_ttl_minutes),
        )
    )
    await db.flush()
    return raw


async def peek_claim_token(db, raw: str) -> VerificationToken | None:
    """Return the LIVE claim token row for a raw value, or None. Read-only (for GET /web/claim).

    'Live' = purpose account_claim, not used, not expired. Does NOT consume.
    """
    now = _now_naive()
    row = (
        await db.execute(
            select(VerificationToken).where(VerificationToken.token_hash == _sha256(raw))
        )
    ).scalar_one_or_none()
    if row is None or row.purpose != CLAIM_PURPOSE or row.used_at is not None or row.expires_at <= now:
        return None
    return row


async def consume_claim_token(db, raw: str) -> tuple[str, str | None]:
    """Atomically consume a claim token. Returns (user_id, invite_code) or raises TokenError.

    The single guarded UPDATE (used_at IS NULL AND not expired AND right purpose) gated on
    rowcount==1 closes the check-then-set race that exchange_auth_code leaves open: under
    WAL two parallel POSTs serialize and the loser sees rowcount=0. Only the winning caller
    proceeds to write username/password + activate, in the same transaction.
    """
    now = _now_naive()
    h = _sha256(raw)
    result = await db.execute(
        update(VerificationToken)
        .where(
            VerificationToken.token_hash == h,
            VerificationToken.used_at.is_(None),
            VerificationToken.purpose == CLAIM_PURPOSE,
            VerificationToken.expires_at > now,
        )
        .values(used_at=now)
    )
    if (result.rowcount or 0) != 1:
        raise TokenError("invalid, expired, or already-used claim token")
    row = (
        await db.execute(select(VerificationToken).where(VerificationToken.token_hash == h))
    ).scalar_one()
    return row.user_id, row.invite_code


async def has_pending_application(db, user_id: str) -> bool:
    """Whether this user has an application row (i.e. arrived via the application channel)."""
    row = (
        await db.execute(select(Application.id).where(Application.user_id == user_id).limit(1))
    ).first()
    return row is not None


# ---------------------------------------------------------------------------
# admin console session (typ="admin", sub="admin" — not tied to a user row)
# ---------------------------------------------------------------------------
def sign_admin_session() -> str:
    """Short-lived session cookie for the secret admin console."""
    iat = _epoch()
    payload = {
        "sub": "admin", "typ": "admin", "iss": CONFIG.token_issuer,
        "iat": iat, "exp": iat + CONFIG.admin_session_hours * 3600, "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, CONFIG.secret_key, algorithm=CONFIG.jwt_alg)


def decode_admin_session(token: str) -> dict:
    """Decode + assert this is an admin session. Raises TokenError otherwise."""
    claims = decode_access_token(token)
    if claims.get("typ") != "admin":
        raise TokenError("not an admin session")
    return claims
