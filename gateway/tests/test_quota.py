from __future__ import annotations

import asyncio
import time
import unittest

from fastapi import HTTPException
from jose import jwt
from starlette.requests import Request

import app as gateway
from meter import Meter


def token(**overrides) -> str:
    claims = {
        "sub": "user-1",
        "iss": gateway.CONFIG.expected_issuer,
        "aud": gateway.CONFIG.expected_aud,
        "scope": "llm",
        "iat": int(time.time()),
        "exp": int(time.time()) + 60,
        "quota_plan": "free",
        "quota_monthly_tokens": 200,
        "quota_rate_per_minute": 2,
        "quota_concurrent_requests": 1,
        "quota_enabled": True,
    }
    claims.update(overrides)
    return jwt.encode(claims, gateway.CONFIG.jwt_secret, algorithm=gateway.CONFIG.jwt_alg)


def request_for(encoded: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "https",
            "server": ("gateway", 8080),
            "path": "/v1/status",
            "query_string": b"",
            "headers": [(b"authorization", f"Bearer {encoded}".encode())],
        }
    )


class QuotaClaimTests(unittest.TestCase):
    def test_verified_claims_become_limits(self) -> None:
        claims = gateway.verify_token(request_for(token()))
        limits = gateway.quota_from_claims(claims)
        self.assertEqual(limits.monthly_tokens, 200)
        self.assertEqual(limits.concurrent_requests, 1)

    def test_disabled_or_incomplete_quota_fails_closed(self) -> None:
        for encoded in (token(quota_enabled=False), token(quota_monthly_tokens=None)):
            with self.subTest(encoded=encoded[-8:]):
                claims = gateway.verify_token(request_for(encoded))
                with self.assertRaises(HTTPException) as raised:
                    gateway.quota_from_claims(claims)
                self.assertEqual(raised.exception.status_code, 403)

    def test_wrong_issuer_is_rejected(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            gateway.verify_token(request_for(token(iss="other-service")))
        self.assertEqual(raised.exception.status_code, 403)

    def test_llm_token_cannot_read_provider_balances(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(gateway.balance(request_for(token())))
        self.assertEqual(raised.exception.status_code, 403)


class MeterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.meter = Meter()

    async def test_monthly_usage_rate_and_concurrency(self) -> None:
        await self.meter.record(
            "user-1",
            {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "deepseek-v4-pro",
        )
        self.assertEqual((await self.meter.snapshot("user-1"))["tokens"], 15)

        allowed, _ = await self.meter.check_limits(
            "user-1", rate_limit_per_minute=1, monthly_limit_tokens=20
        )
        self.assertTrue(allowed)
        allowed, reason = await self.meter.check_limits(
            "user-1", rate_limit_per_minute=1, monthly_limit_tokens=20
        )
        self.assertFalse(allowed)
        self.assertIn("rate limit", reason or "")

        self.assertTrue(await self.meter.acquire_concurrency("user-1", 1))
        self.assertFalse(await self.meter.acquire_concurrency("user-1", 1))
        await self.meter.release_concurrency("user-1")
        self.assertTrue(await self.meter.acquire_concurrency("user-1", 1))

    async def test_monthly_limit_is_enforced(self) -> None:
        await self.meter.record(
            "user-2",
            {"prompt_tokens": 20, "completion_tokens": 0, "total_tokens": 20},
            "deepseek-v4-pro",
        )
        allowed, reason = await self.meter.check_limits(
            "user-2", rate_limit_per_minute=10, monthly_limit_tokens=20
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "monthly token limit reached")


if __name__ == "__main__":
    unittest.main()
