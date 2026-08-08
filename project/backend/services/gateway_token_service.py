"""Issue narrowly scoped service tokens for the internal AI gateway."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from core.config import settings


def issue_gateway_token(user_id: str) -> str:
    secret = settings.official_gateway_jwt_secret
    if not secret:
        raise RuntimeError("VONISH_GATEWAY_JWT_SECRET is not configured")
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iss": "vonish-agent",
            "aud": "vonish-gateway",
            "scope": "llm",
            "iat": now,
            "exp": now + timedelta(minutes=settings.official_gateway_token_ttl_minutes),
        },
        secret,
        algorithm="HS256",
    )
