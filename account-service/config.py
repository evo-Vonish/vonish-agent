"""account-service configuration.

The single source of truth for accounts + tokens. SQLite backend, tuned for
"stable and accurate at low concurrency": WAL + foreign keys + busy_timeout.
Shares SECRET_KEY with the gateway so gateway can verify the tokens we sign.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


class Config:
    # --- database (SQLite; absolute path so cwd never matters) ---
    db_path: str = _env("ACCOUNT_DB_PATH", str(BASE_DIR / "data" / "accounts.db"))
    database_url: str = _env("ACCOUNT_DATABASE_URL", "")  # overrides db_path if set

    # --- auth / tokens (SECRET_KEY MUST match the gateway + app) ---
    secret_key: str = _env("ACCOUNT_SECRET_KEY", "dev-secret-key-change-in-production")
    jwt_alg: str = _env("ACCOUNT_JWT_ALG", "HS256")
    token_issuer: str = _env("ACCOUNT_TOKEN_ISSUER", "vonish-account")
    access_ttl_minutes: int = int(_env("ACCOUNT_ACCESS_TTL_MINUTES", "10"))
    refresh_ttl_days: int = int(_env("ACCOUNT_REFRESH_TTL_DAYS", "14"))  # idle timeout
    refresh_absolute_days: int = int(_env("ACCOUNT_REFRESH_ABSOLUTE_DAYS", "90"))  # hard family cap
    password_pepper: str = _env("ACCOUNT_PASSWORD_PEPPER", "")  # HMAC pepper, kept out of the DB
    gateway_token_ttl_minutes: int = int(_env("ACCOUNT_GATEWAY_TTL_MINUTES", "15"))
    gateway_audience: str = _env("ACCOUNT_GATEWAY_AUD", "vonish-gateway")
    auth_code_ttl_seconds: int = int(_env("ACCOUNT_AUTH_CODE_TTL_SECONDS", "60"))  # PKCE code

    # --- rate limiting (shared Redis on the server; in-memory locally) ---
    redis_url: str = _env("ACCOUNT_REDIS_URL", "")  # e.g. redis://127.0.0.1:6379/2; empty = in-memory

    # --- website session cookie (httpOnly; the browser never sees the raw token in JS) ---
    cookie_name: str = _env("ACCOUNT_COOKIE_NAME", "vonish_session")
    cookie_secure: bool = _env("ACCOUNT_COOKIE_SECURE", "true").lower() == "true"  # HTTPS only
    cookie_samesite: str = _env("ACCOUNT_COOKIE_SAMESITE", "lax")  # CSRF mitigation
    web_session_hours: int = int(_env("ACCOUNT_WEB_SESSION_HOURS", "8"))

    # --- verification / reset token lifetimes ---
    verify_ttl_hours: int = int(_env("ACCOUNT_VERIFY_TTL_HOURS", "24"))
    reset_ttl_minutes: int = int(_env("ACCOUNT_RESET_TTL_MINUTES", "30"))

    # --- registration: two-stage claim token (get a token first, set username+password later) ---
    # The claim token is an intermediate value minted at Stage 1 (invite or application)
    # and consumed at Stage 2 (the setup page) to activate the account. Delivered via a
    # short-lived, one-time, httpOnly cookie scoped to /web/claim (never in the URL).
    claim_ttl_minutes: int = int(_env("ACCOUNT_CLAIM_TTL_MINUTES", "15"))
    claim_cookie_name: str = _env("ACCOUNT_CLAIM_COOKIE", "vonish_claim")
    claim_csrf_cookie_name: str = _env("ACCOUNT_CLAIM_CSRF_COOKIE", "vonish_claim_csrf")
    # Public origin used by the Origin/Referer CSRF check on state-changing web routes.
    public_origin: str = _env("ACCOUNT_PUBLIC_ORIGIN", "https://account.vonish.dev")
    # Application-channel (pending_review) accounts are usable BEFORE manual review, so
    # their spend is bounded: a small starter daily_limit + balance 0 (never auto-credited)
    # + a SHORT gateway-token TTL so reject-to-lockout latency is small.
    pending_starter_daily_limit: int = int(_env("ACCOUNT_PENDING_DAILY_LIMIT", "0"))
    pending_gateway_ttl_minutes: int = int(_env("ACCOUNT_PENDING_GATEWAY_TTL_MINUTES", "5"))
    # Reaper: reclaim abandoned 'claiming' users + expired tokens, refund unused invite seats.
    reaper_interval_seconds: int = int(_env("ACCOUNT_REAPER_INTERVAL_SECONDS", "900"))
    # Global ceiling on outstanding application-channel accounts (claiming + pending_review)
    # awaiting review; over it, /web/apply returns the same generic error (ceiling invisible).
    pending_outstanding_max: int = int(_env("ACCOUNT_PENDING_OUTSTANDING_MAX", "500"))

    # --- login hardening ---
    lockout_base_seconds: int = int(_env("ACCOUNT_LOCKOUT_BASE_SECONDS", "1"))
    lockout_max_seconds: int = int(_env("ACCOUNT_LOCKOUT_MAX_SECONDS", "900"))

    # --- admin console (the secret command box on the register page) ---
    # The "邀请码" box is secretly a command line. These two secret strings are the
    # only ones who know them (Vonish). On the surface the box is just an invite
    # field; a wrong command is indistinguishable from a bad invite code.
    #   cmd 1 (admin_command in the box) + admin_password (in the password field)
    #         → open the admin console.
    #   cmd 2 (bypass_command in the box) → register the account WITHOUT an invite.
    # Empty value = that feature is disabled (secure default).
    admin_command: str = _env("ACCOUNT_ADMIN_COMMAND", "")
    admin_password: str = _env("ACCOUNT_ADMIN_PASSWORD", "")
    bypass_command: str = _env("ACCOUNT_BYPASS_COMMAND", "")
    admin_cookie_name: str = _env("ACCOUNT_ADMIN_COOKIE", "vonish_admin")
    admin_session_hours: int = int(_env("ACCOUNT_ADMIN_SESSION_HOURS", "4"))
    # "salted" admin URL: the admin console page AND its API live under this
    # unguessable path so knowing the domain isn't enough to find the console.
    # Default "/admin" keeps tests/back-compat; deployment sets a random suffix
    # (e.g. /admin-9f3a2b7c). Normalized to a single leading slash, no trailing.
    admin_path: str = "/" + (_env("ACCOUNT_ADMIN_PATH", "admin").strip("/") or "admin")

    # --- gateway (admin balance/health queries go through the key-broker gateway) ---
    gateway_base: str = _env("ACCOUNT_GATEWAY_BASE", "http://127.0.0.1:8080")

    # --- serving ---
    host: str = _env("ACCOUNT_HOST", "127.0.0.1")
    port: int = int(_env("ACCOUNT_PORT", "8070"))

    # SQLite pragmas applied to every connection (the "stable + accurate" rules).
    sqlite_busy_timeout_ms: int = int(_env("ACCOUNT_SQLITE_BUSY_TIMEOUT_MS", "5000"))


CONFIG = Config()


def sqlite_url() -> str:
    if CONFIG.database_url:
        return CONFIG.database_url
    p = Path(CONFIG.db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{p.as_posix()}"
