"""Opaque browser sessions for an external identity provider."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from core.config import settings

SESSION_COOKIE = "vonish_session"
CSRF_COOKIE = "vonish_csrf"
TRANSACTION_COOKIE = "vonish_oidc_transaction"


def opaque_secret(bytes_count: int = 32) -> str:
    return secrets.token_urlsafe(bytes_count)


def secret_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_tokens(tokens: dict[str, Any]) -> str:
    payload = json.dumps(tokens, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return _fernet().encrypt(payload).decode("ascii")


def decrypt_tokens(value: str) -> dict[str, Any]:
    try:
        payload = json.loads(_fernet().decrypt(value.encode("ascii")))
    except (InvalidToken, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid encrypted session") from exc
    if not isinstance(payload, dict):
        raise ValueError("invalid encrypted session payload")
    return payload
