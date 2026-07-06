"""Secret encryption helpers for persisted backend credentials.

Secrets are versioned so old database values remain readable while new values
can move to stronger storage without a schema change.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import os
import sys

from cryptography.fernet import Fernet

from core.config import settings

# ---------------------------------------------------------------------------
# Windows-only DPAPI machinery.
#
# ``ctypes.wintypes`` and ``ctypes.get_last_error`` exist only on Windows, and
# ``_DataBlob`` references ``wintypes.DWORD`` at class-definition time, so the
# whole block must be gated behind a platform check — otherwise importing this
# module on Linux (the Tokyo cloud deploy) raises ImportError and takes the
# entire backend down. On non-Windows the Fernet path is always used and these
# symbols are never referenced (see ``_windows_dpapi_available``).
# ---------------------------------------------------------------------------
_IS_WINDOWS = os.name == "nt" and sys.platform.startswith("win")

DPAPI_PREFIX = "v2:dpapi:"
FERNET_PREFIX = "v2:fernet:"
LEGACY_FERNET_PREFIX = "v1:fernet:"
_DPAPI_ENTROPY = b"VonishAgent:api-provider-config:v2"


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def _windows_dpapi_available() -> bool:
    return _IS_WINDOWS


if _IS_WINDOWS:
    from ctypes import (
        POINTER,
        Structure,
        byref,
        c_byte,
        c_void_p,
        cast,
        create_string_buffer,
        get_last_error,
        string_at,
        wintypes,
    )

    class _DataBlob(Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", POINTER(c_byte)),
        ]

    def _blob(data: bytes) -> tuple[_DataBlob, object]:
        buffer = create_string_buffer(data)
        return _DataBlob(len(data), cast(buffer, POINTER(c_byte))), buffer

    def _dpapi_protect(data: bytes) -> bytes:
        if not _windows_dpapi_available():
            raise RuntimeError("Windows DPAPI is not available")

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        crypt32.CryptProtectData.argtypes = [
            POINTER(_DataBlob),
            wintypes.LPCWSTR,
            POINTER(_DataBlob),
            c_void_p,
            c_void_p,
            wintypes.DWORD,
            POINTER(_DataBlob),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [c_void_p]
        kernel32.LocalFree.restype = c_void_p

        in_blob, in_buffer = _blob(data)
        entropy_blob, entropy_buffer = _blob(_DPAPI_ENTROPY)
        out_blob = _DataBlob()
        ok = crypt32.CryptProtectData(
            byref(in_blob),
            "VonishAgent API credential",
            byref(entropy_blob),
            None,
            None,
            0x1,  # CRYPTPROTECT_UI_FORBIDDEN
            byref(out_blob),
        )
        _ = (in_buffer, entropy_buffer)
        if not ok:
            raise OSError(get_last_error(), "CryptProtectData failed")

        try:
            return string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(cast(out_blob.pbData, c_void_p))

    def _dpapi_unprotect(data: bytes) -> bytes:
        if not _windows_dpapi_available():
            raise RuntimeError("Windows DPAPI is not available")

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        crypt32.CryptUnprotectData.argtypes = [
            POINTER(_DataBlob),
            POINTER(wintypes.LPWSTR),
            POINTER(_DataBlob),
            c_void_p,
            c_void_p,
            wintypes.DWORD,
            POINTER(_DataBlob),
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [c_void_p]
        kernel32.LocalFree.restype = c_void_p

        in_blob, in_buffer = _blob(data)
        entropy_blob, entropy_buffer = _blob(_DPAPI_ENTROPY)
        out_blob = _DataBlob()
        ok = crypt32.CryptUnprotectData(
            byref(in_blob),
            None,
            byref(entropy_blob),
            None,
            None,
            0x1,  # CRYPTPROTECT_UI_FORBIDDEN
            byref(out_blob),
        )
        _ = (in_buffer, entropy_buffer)
        if not ok:
            raise OSError(get_last_error(), "CryptUnprotectData failed")

        try:
            return string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(cast(out_blob.pbData, c_void_p))


def secret_backend() -> str:
    """Return the preferred encryption backend for newly stored secrets."""
    return "windows-dpapi" if _windows_dpapi_available() else "fernet"


def encrypt_secret(value: str) -> str:
    """Encrypt a secret for database storage."""
    data = value.encode("utf-8")
    if _windows_dpapi_available():
        token = base64.urlsafe_b64encode(_dpapi_protect(data)).decode("ascii")
        return f"{DPAPI_PREFIX}{token}"
    return f"{FERNET_PREFIX}{_fernet().encrypt(data).decode('utf-8')}"


def decrypt_secret(value: str) -> str:
    """Decrypt a database-stored secret."""
    if value.startswith(DPAPI_PREFIX):
        token = value.removeprefix(DPAPI_PREFIX).encode("ascii")
        return _dpapi_unprotect(base64.urlsafe_b64decode(token)).decode("utf-8")

    if value.startswith(FERNET_PREFIX):
        token = value.removeprefix(FERNET_PREFIX)
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")

    if value.startswith(LEGACY_FERNET_PREFIX):
        token = value.removeprefix(LEGACY_FERNET_PREFIX)
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")

    # Legacy values created before versioned storage.
    return _fernet().decrypt(value.encode("utf-8")).decode("utf-8")


def needs_secret_migration(value: str) -> bool:
    """Return whether a stored secret should be rewritten in the preferred format."""
    if not value:
        return False
    preferred = DPAPI_PREFIX if _windows_dpapi_available() else FERNET_PREFIX
    return not value.startswith(preferred)


def mask_secret(value: str) -> str:
    """Return a non-sensitive display version of a secret."""
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"
