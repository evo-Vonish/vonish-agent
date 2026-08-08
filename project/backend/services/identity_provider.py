"""External identity-provider contract and the standard OIDC adapter.

The application owns no passwords, registration records, or refresh-token
database. Authentication is delegated to a configured OpenID Connect provider;
ZITADEL is the production provider today, but the interface is provider-neutral.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
import jwt

from core.config import settings


class IdentityRejected(Exception):
    """The provider rejected or could not validate the supplied credential."""


class IdentityUnavailable(Exception):
    """The external identity provider could not be reached."""


@dataclass(frozen=True)
class ExternalIdentity:
    issuer: str
    subject: str
    username: str
    email: str
    claims: dict[str, Any]


class IdentityProvider(Protocol):
    @property
    def configured(self) -> bool: ...

    @property
    def issuer(self) -> str: ...

    async def authorization_url(self, params: dict[str, str]) -> str: ...

    async def exchange_code(self, code: str, redirect_uri: str, verifier: str) -> dict[str, Any]: ...

    async def validate_id_token(self, token: str, nonce: str) -> dict[str, Any]: ...

    async def authenticate_access_token(self, token: str) -> ExternalIdentity: ...

    async def refresh(self, refresh_token: str) -> dict[str, Any]: ...

    async def userinfo(self, access_token: str) -> dict[str, Any]: ...

    async def revoke(self, refresh_token: str) -> None: ...

    async def end_session_url(self, params: dict[str, str]) -> str: ...


class OidcIdentityProvider:
    """OpenID Connect adapter discovered from the configured issuer."""

    _timeout = httpx.Timeout(8.0, connect=3.0)

    def __init__(self) -> None:
        self._metadata_cache: dict[str, Any] | None = None
        self._metadata_until = 0.0
        self._jwks_cache: dict[str, Any] | None = None
        self._jwks_until = 0.0
        self._lock = asyncio.Lock()
        self._introspection_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    @property
    def issuer(self) -> str:
        return settings.account_oidc_issuer.rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.issuer and settings.account_oidc_client_id)

    async def _metadata(self, *, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force and self._metadata_cache is not None and now < self._metadata_until:
            return self._metadata_cache
        if not self.configured:
            raise IdentityUnavailable("external identity provider is not configured")
        async with self._lock:
            now = time.monotonic()
            if not force and self._metadata_cache is not None and now < self._metadata_until:
                return self._metadata_cache
            try:
                async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
                    response = await client.get(f"{self.issuer}/.well-known/openid-configuration")
                    response.raise_for_status()
                    payload = response.json()
            except (httpx.HTTPError, ValueError, TypeError) as exc:
                raise IdentityUnavailable("OIDC discovery failed") from exc
            if not isinstance(payload, dict) or payload.get("issuer", "").rstrip("/") != self.issuer:
                raise IdentityRejected("OIDC discovery issuer mismatch")
            self._metadata_cache = payload
            self._metadata_until = now + 3600
            return payload

    async def _jwks(self, *, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force and self._jwks_cache is not None and now < self._jwks_until:
            return self._jwks_cache
        metadata = await self._metadata(force=force)
        uri = str(metadata.get("jwks_uri") or "")
        if not uri:
            raise IdentityRejected("OIDC discovery contains no jwks_uri")
        try:
            async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
                response = await client.get(uri)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise IdentityUnavailable("OIDC key retrieval failed") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
            raise IdentityRejected("OIDC JWKS response contains no keys")
        self._jwks_cache = payload
        self._jwks_until = now + 3600
        return payload

    async def _decode(self, token: str, *, audience: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise IdentityRejected("invalid token header") from exc
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise IdentityRejected("unsupported token header")
        key: dict[str, Any] | None = None
        for force in (False, True):
            jwks = await self._jwks(force=force)
            key = next((item for item in jwks["keys"] if item.get("kid") == header["kid"]), None)
            if key is not None:
                break
        if key is None:
            raise IdentityRejected("unknown signing key")
        try:
            return jwt.decode(
                token,
                jwt.PyJWK.from_dict(key).key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=audience,
                leeway=30,
            )
        except jwt.PyJWTError as exc:
            raise IdentityRejected("token validation failed") from exc

    async def authorization_url(self, params: dict[str, str]) -> str:
        metadata = await self._metadata()
        endpoint = str(metadata.get("authorization_endpoint") or "")
        if not endpoint:
            raise IdentityUnavailable("provider has no authorization endpoint")
        return f"{endpoint}?{urlencode(params)}"

    async def exchange_code(self, code: str, redirect_uri: str, verifier: str) -> dict[str, Any]:
        metadata = await self._metadata()
        try:
            async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
                response = await client.post(
                    str(metadata["token_endpoint"]),
                    data={
                        "grant_type": "authorization_code",
                        "client_id": settings.account_oidc_client_id,
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "code_verifier": verifier,
                    },
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise IdentityRejected("authorization-code exchange failed") from exc
        if not isinstance(payload, dict) or not payload.get("access_token") or not payload.get("id_token"):
            raise IdentityRejected("provider returned an invalid token response")
        return payload

    async def validate_id_token(self, token: str, nonce: str) -> dict[str, Any]:
        payload = await self._decode(token, audience=settings.account_oidc_client_id)
        actual = str(payload.get("nonce") or "")
        if not actual or not hmac.compare_digest(actual, nonce):
            raise IdentityRejected("ID token nonce mismatch")
        if not str(payload.get("sub") or "").strip():
            raise IdentityRejected("ID token contains no subject")
        return payload

    async def _introspect(self, token: str) -> dict[str, Any] | None:
        if not settings.account_oidc_api_client_id or not settings.account_oidc_api_client_secret:
            return None
        key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.monotonic()
        cached = self._introspection_cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
        metadata = await self._metadata()
        endpoint = str(metadata.get("introspection_endpoint") or "")
        if not endpoint:
            return None
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                trust_env=False,
                auth=(settings.account_oidc_api_client_id, settings.account_oidc_api_client_secret),
            ) as client:
                response = await client.post(
                    endpoint,
                    data={"token": token, "token_type_hint": "access_token"},
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise IdentityUnavailable("token introspection failed") from exc
        if not isinstance(payload, dict):
            raise IdentityRejected("invalid introspection response")
        ttl = max(1, min(settings.account_oidc_introspection_cache_seconds, 60))
        if len(self._introspection_cache) >= 1024:
            self._introspection_cache.clear()
        self._introspection_cache[key] = (now + ttl, payload)
        return payload

    async def authenticate_access_token(self, token: str) -> ExternalIdentity:
        audience = settings.account_oidc_audience or settings.account_oidc_client_id
        payload = await self._decode(token, audience=audience)
        party = str(payload.get("azp") or payload.get("client_id") or "")
        if party != settings.account_oidc_client_id:
            raise IdentityRejected("access token client mismatch")
        state = await self._introspect(token)
        if state is not None and not state.get("active"):
            raise IdentityRejected("access token is inactive")
        if state is not None:
            state_client = str(state.get("client_id") or state.get("azp") or "")
            if state_client != settings.account_oidc_client_id:
                raise IdentityRejected("introspected token client mismatch")
        subject = str(payload.get("sub") or "").strip()
        if not subject:
            raise IdentityRejected("access token contains no subject")
        username = str(payload.get("preferred_username") or (state or {}).get("username") or subject).strip()
        email = str(payload.get("email") or (state or {}).get("email") or "").strip()
        return ExternalIdentity(self.issuer, subject, username or subject, email, payload)

    async def refresh(self, refresh_token: str) -> dict[str, Any]:
        metadata = await self._metadata()
        try:
            async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
                response = await client.post(
                    str(metadata["token_endpoint"]),
                    data={
                        "grant_type": "refresh_token",
                        "client_id": settings.account_oidc_client_id,
                        "refresh_token": refresh_token,
                    },
                    headers={"Accept": "application/json"},
                )
                if response.status_code != 200:
                    raise IdentityRejected("refresh token was rejected")
                payload = response.json()
        except IdentityRejected:
            raise
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise IdentityUnavailable("token refresh failed") from exc
        if not isinstance(payload, dict) or not payload.get("access_token"):
            raise IdentityRejected("provider returned an invalid refresh response")
        return payload

    async def userinfo(self, access_token: str) -> dict[str, Any]:
        metadata = await self._metadata()
        endpoint = str(metadata.get("userinfo_endpoint") or "")
        if not endpoint:
            return {}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
                response = await client.get(
                    endpoint,
                    headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError, TypeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    async def revoke(self, refresh_token: str) -> None:
        metadata = await self._metadata()
        endpoint = str(metadata.get("revocation_endpoint") or "")
        if not endpoint:
            return
        try:
            async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
                await client.post(
                    endpoint,
                    data={
                        "token": refresh_token,
                        "token_type_hint": "refresh_token",
                        "client_id": settings.account_oidc_client_id,
                    },
                )
        except httpx.HTTPError:
            return

    async def end_session_url(self, params: dict[str, str]) -> str:
        metadata = await self._metadata()
        endpoint = str(metadata.get("end_session_endpoint") or "")
        return f"{endpoint}?{urlencode(params)}" if endpoint else ""


_PROVIDER: IdentityProvider = OidcIdentityProvider()


def get_identity_provider() -> IdentityProvider:
    return _PROVIDER
