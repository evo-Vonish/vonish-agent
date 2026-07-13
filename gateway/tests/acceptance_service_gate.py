"""Acceptance for the gateway's account-service kill switch.

Verifies: fail-open when account-service is unreachable, 503 when the admin
turns api_service_enabled off, and the config off-switch bypassing the gate.

Run:
    cd F:\\Projects\\VonishAgent\\gateway
    ..\\project\\backend\\.venv\\Scripts\\python.exe tests\\acceptance_service_gate.py
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ["VONISH_GATEWAY_ACCOUNT_BASE"] = "http://127.0.0.1:59998"  # dead on purpose

from fastapi.testclient import TestClient  # noqa: E402
from jose import jwt  # noqa: E402

import app as gw  # noqa: E402

client = TestClient(gw.app)
now = int(time.time())
token = jwt.encode(
    {"sub": "tester", "aud": "vonish-gateway", "iss": "vonish-account", "iat": now, "exp": now + 600},
    gw.CONFIG.jwt_secret, algorithm="HS256",
)
H = {"Authorization": f"Bearer {token}"}
BODY = {"model": "deepseek-v4-pro", "messages": [{"role": "user", "content": "hi"}]}

_passed = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global _passed
    if cond:
        _passed += 1
        print(f"[PASS] {name}")
    else:
        print(f"[FAIL] {name}  {extra}")
        raise SystemExit(1)


check("health", client.get("/health").json()["status"] == "ok")

# 1. FAIL-OPEN: account-service unreachable -> the gate lets traffic through
#    (it then dies on the unconfigured provider, which is a DIFFERENT 503 message).
r = client.post("/v1/chat/completions", headers=H, json=BODY)
check("fail-open when account-service dead",
      r.status_code == 503 and "not configured" in str(r.json()["detail"]), r.text)

# 2. KILL SWITCH: prime the cache as disabled -> admin 503 before any provider work
gw._svc_cache.update({"checked_at": time.monotonic() + 10_000, "enabled": False})
r = client.post("/v1/chat/completions", headers=H, json=BODY)
check("503 when admin disabled the API service",
      r.status_code == 503 and "disabled by the administrator" in str(r.json()["detail"]), r.text)

# 3. CONFIG OFF-SWITCH: account_status_check=false skips the gate entirely
gw.CONFIG.account_status_check = False
r = client.post("/v1/chat/completions", headers=H, json=BODY)
check("gate skipped when check disabled",
      r.status_code == 503 and "not configured" in str(r.json()["detail"]), r.text)
gw.CONFIG.account_status_check = True

# 4. auth still required ahead of the gate
check("401 without token", client.post("/v1/chat/completions", json=BODY).status_code == 401)

print(f"\nALL {_passed} CHECKS PASSED")
