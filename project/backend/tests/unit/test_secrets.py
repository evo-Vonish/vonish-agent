from __future__ import annotations

from core import secrets


def test_encrypt_secret_round_trip_uses_versioned_prefix() -> None:
    token = secrets.encrypt_secret("sk-test-secret")

    assert token.startswith((secrets.DPAPI_PREFIX, secrets.FERNET_PREFIX))
    assert token != "sk-test-secret"
    assert secrets.decrypt_secret(token) == "sk-test-secret"
    assert not secrets.needs_secret_migration(token)


def test_legacy_fernet_secret_stays_readable() -> None:
    legacy = secrets._fernet().encrypt(b"sk-legacy-secret").decode("utf-8")

    assert secrets.decrypt_secret(legacy) == "sk-legacy-secret"
    assert secrets.needs_secret_migration(legacy)


def test_mask_secret_never_reveals_full_value() -> None:
    assert secrets.mask_secret("sk-1234567890") == "sk-1...7890"
    assert secrets.mask_secret("short") == "*****"
