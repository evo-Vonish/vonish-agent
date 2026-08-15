from __future__ import annotations

import uuid

import jwt
import pytest
from sqlalchemy import inspect as sa_inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

from api.account import account_config
from core import auth
from core.config import settings
from db.session import _run_lightweight_migrations
from services.gateway_token_service import issue_gateway_token


def test_local_account_registry_is_not_configurable() -> None:
    assert not hasattr(settings, "auth_users_json")
    assert not hasattr(settings, "auth_admin_password")
    assert not hasattr(settings, "account_service_base")


@pytest.mark.anyio
async def test_local_mode_exposes_no_login_provider(monkeypatch) -> None:
    monkeypatch.setattr(settings, "auth_required", False)
    monkeypatch.setattr(settings, "account_oidc_issuer", "")
    monkeypatch.setattr(settings, "account_oidc_client_id", "")

    result = await account_config()

    assert result["account_required"] is False
    assert result["login_enabled"] is False
    assert result["login_url"] == ""


def test_cloud_subject_mapping_preserves_live_user_ids() -> None:
    subject = "existing-zitadel-subject"
    expected = uuid.uuid5(uuid.NAMESPACE_URL, f"vonish-account-subject:{subject}")
    assert auth._account_user_uuid(subject) == str(expected)


def test_admin_authorization_uses_oidc_subject_not_username(monkeypatch) -> None:
    monkeypatch.setattr(settings, "account_admin_subjects", "admin-subject, backup-subject")

    admin = auth.User(
        id=auth._account_user_uuid("admin-subject"),
        username="renamed-admin",
    )
    impostor = auth.User(
        id=auth._account_user_uuid("ordinary-subject"),
        username="Admin",
    )

    assert auth.is_account_admin_subject("admin-subject") is True
    assert auth.is_account_admin_user(admin) is True
    assert auth.is_account_admin_user(impostor) is False


def test_gateway_token_uses_dedicated_service_secret(monkeypatch) -> None:
    secret = "test-gateway-secret-at-least-32-bytes"
    monkeypatch.setattr(settings, "official_gateway_jwt_secret", secret)
    monkeypatch.setattr(settings, "official_gateway_token_ttl_minutes", 5)
    monkeypatch.setattr(settings, "official_gateway_quota_enabled", True)
    monkeypatch.setattr(settings, "official_gateway_quota_plan", "standard")
    monkeypatch.setattr(settings, "official_gateway_quota_monthly_tokens", 2_000_000)
    monkeypatch.setattr(settings, "official_gateway_quota_rate_per_minute", 60)
    monkeypatch.setattr(settings, "official_gateway_quota_concurrent_requests", 4)

    token = issue_gateway_token("user-123")
    claims = jwt.decode(
        token,
        secret,
        algorithms=["HS256"],
        audience="vonish-gateway",
        issuer="vonish-agent",
    )

    assert claims["sub"] == "user-123"
    assert claims["scope"] == "llm"
    assert claims["quota_enabled"] is True
    assert claims["quota_plan"] == "standard"
    assert claims["quota_monthly_tokens"] == 2_000_000
    assert claims["quota_rate_per_minute"] == 60
    assert claims["quota_concurrent_requests"] == 4


@pytest.mark.anyio
async def test_existing_oidc_sessions_gain_issuer_namespace(monkeypatch) -> None:
    monkeypatch.setattr(settings, "account_oidc_issuer", "https://identity.example")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "CREATE TABLE account_sessions ("
                "id_hash VARCHAR(64) PRIMARY KEY, subject VARCHAR(255) NOT NULL)"
            )
        )
        await connection.execute(
            text("INSERT INTO account_sessions (id_hash, subject) VALUES ('session', 'subject')")
        )
        await _run_lightweight_migrations(connection)

        columns = await connection.run_sync(
            lambda sync_connection: {
                item["name"] for item in sa_inspect(sync_connection).get_columns("account_sessions")
            }
        )
        issuer = (
            await connection.execute(
                text("SELECT issuer FROM account_sessions WHERE id_hash = 'session'")
            )
        ).scalar_one()

    await engine.dispose()
    assert "issuer" in columns
    assert issuer == "https://identity.example"
