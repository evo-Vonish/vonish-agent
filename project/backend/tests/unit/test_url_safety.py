"""Unit tests for SSRF URL safety gate."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from core.url_safety import UnsafeUrlError, assert_safe_public_http_url


def test_blocks_loopback_literal():
    with pytest.raises(UnsafeUrlError):
        assert_safe_public_http_url("http://127.0.0.1:18481/health")


def test_blocks_localhost():
    with pytest.raises(UnsafeUrlError):
        assert_safe_public_http_url("http://localhost/health")


def test_blocks_private_literal():
    with pytest.raises(UnsafeUrlError):
        assert_safe_public_http_url("http://10.0.0.1/")


def test_blocks_link_local_metadata():
    with pytest.raises(UnsafeUrlError):
        assert_safe_public_http_url("http://169.254.169.254/latest/meta-data/")


def test_rejects_non_http_scheme():
    with pytest.raises(UnsafeUrlError):
        assert_safe_public_http_url("file:///etc/passwd")


def test_allows_public_resolved_host():
    # Avoid relying on live DNS (may be sinkholed to 198.18/15 on some hosts).
    fake = [(None, None, None, None, ("93.184.216.34", 443))]
    with patch("core.url_safety.socket.getaddrinfo", return_value=fake):
        url = assert_safe_public_http_url("https://example.com/")
    assert url.startswith("https://example.com")
