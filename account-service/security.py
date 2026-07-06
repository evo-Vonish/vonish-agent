"""Password hashing (Argon2id) + brute-force lockout math.

- OWASP #1 algorithm: Argon2id. We pick m=19456 (19 MiB), t=2, p=1 — OWASP says
  it's equal-strength to the 46 MiB/t=1 profile but lighter on RAM, which suits
  the 2C/2G box (and limits the login-flood memory-DoS lever).
- Optional pepper: HMAC the password with a secret kept OUTSIDE the DB, so a bare
  DB dump still can't be brute-forced. Rotatable via a key-id prefix later.
- Lockout is tied to the ACCOUNT (not the IP, so rotating IPs can't evade it),
  with exponential backoff.
"""

from __future__ import annotations

import hashlib
import hmac

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from config import CONFIG

# m=19456 KiB (19 MiB), t=2, p=1 — OWASP 2024 recommended (RAM-lighter profile).
_ph = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)


def _peppered(password: str) -> str:
    pep = CONFIG.password_pepper
    if not pep:
        return password
    return hmac.new(pep.encode("utf-8"), password.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_password(password: str) -> str:
    """Return an Argon2id hash (self-describing: $argon2id$v=19$m=...,t=...,p=...$salt$hash)."""
    return _ph.hash(_peppered(password))


def verify_password(password: str, hashed: str | None) -> bool:
    """Constant-ish verification; never raises. False for any mismatch/bad hash/None."""
    if not hashed:
        return False
    try:
        _ph.verify(hashed, _peppered(password))
        return True
    except (VerifyMismatchError, VerificationError, InvalidHashError, Exception):
        return False


def needs_rehash(hashed: str) -> bool:
    """True if the stored hash used weaker params than current — rehash on next login."""
    try:
        return _ph.check_needs_rehash(hashed)
    except Exception:
        return False


def lockout_seconds(failed_count: int) -> int:
    """Exponential backoff tied to the account: base * 2^(n-1), capped.

    0/1 fails -> no lock; then 1s, 2s, 4s, ... up to lockout_max_seconds.
    """
    if failed_count <= 1:
        return 0
    delay = CONFIG.lockout_base_seconds * (2 ** (failed_count - 2))
    return int(min(delay, CONFIG.lockout_max_seconds))
