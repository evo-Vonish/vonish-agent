"""Acceptance for the admin password LOGIN gate (in-process TestClient).

The first-run setup UI/endpoint were removed after the owner set the password;
the admin password now lives as an Argon2id hash in the ServiceFlag row
'admin_password_hash' (seeded here directly, as a real deploy would seed it once).
Covers: no cookie -> LOGIN page (never setup), wrong/right password, the /setup
endpoint is gone (404/405), short password rejected, CSRF, plain /admin behavior.

Run:
    cd F:\\Projects\\VonishAgent\\account-service
    ..\\project\\backend\\.venv\\Scripts\\python.exe tests\\acceptance_admin_password.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_tmpdir = tempfile.mkdtemp(prefix="acct-adminpw-test-")
os.environ["ACCOUNT_DB_PATH"] = str(Path(_tmpdir) / "test.db")
os.environ["ACCOUNT_ADMIN_PATH"] = "admin"  # plain /admin (salt removed)
os.environ["ACCOUNT_COOKIE_SECURE"] = "false"
os.environ["ACCOUNT_PUBLIC_ORIGIN"] = "http://testserver"

from fastapi.testclient import TestClient  # noqa: E402

import deps  # noqa: E402
from config import CONFIG  # noqa: E402
from db import SessionLocal, init_db  # noqa: E402
from main import app  # noqa: E402
from models import ServiceFlag  # noqa: E402
from security import hash_password  # noqa: E402

deps.limiter.enabled = False
asyncio.run(init_db())

BASE = CONFIG.admin_path  # "/admin"
ADMIN_PW = "s3cret-admin-pw"
ORIGIN = {"Origin": "http://testserver"}
_fail = 0


def check(name: str, ok: bool) -> None:
    global _fail
    print(("  OK  " if ok else " FAIL ") + name)
    if not ok:
        _fail += 1


def client() -> TestClient:
    return TestClient(app)


async def _seed_admin_password(pw: str) -> None:
    async with SessionLocal() as db:
        db.add(ServiceFlag(key="admin_password_hash", value=hash_password(pw)))
        await db.commit()


# 1. Before a password is seeded: the URL shows the LOGIN gate (never setup).
c = client()
r = c.get(BASE, follow_redirects=False)
check("plain /admin 200 (login gate, not setup)", r.status_code == 200 and "/login" in r.text)
check("no first-run setup UI present", "首次设置" not in r.text and "/setup" not in r.text)

# 2. The removed /setup endpoint no longer exists.
r = c.post(BASE + "/setup", json={"password": ADMIN_PW}, headers=ORIGIN)
check("/setup endpoint removed (404/405)", r.status_code in (404, 405))

# 3. Seed the admin password (as a one-off deploy seed would).
asyncio.run(_seed_admin_password(ADMIN_PW))

# 4. CSRF: cross-origin login refused.
r = client().post(BASE + "/login", json={"password": ADMIN_PW}, headers={"Origin": "http://evil.example"})
check("login rejects cross-origin (CSRF)", r.status_code in (400, 403))

# 5. Wrong password 401.
c2 = client()
r = c2.post(BASE + "/login", json={"password": "wrong-password-1"}, headers=ORIGIN)
check("wrong password 401", r.status_code == 401)

# 6. Right password grants an admin cookie + the URL then renders the console.
r = c2.post(BASE + "/login", json={"password": ADMIN_PW}, headers=ORIGIN)
check("right password ok + cookie", r.status_code == 200
      and r.json().get("redirect") == BASE and CONFIG.admin_cookie_name in r.cookies)
r = c2.get(BASE, follow_redirects=False)
check("console renders with admin cookie", r.status_code == 200 and "首次设置" not in r.text)

# 7. A fresh client (no cookie) still sees the LOGIN page.
r = client().get(BASE, follow_redirects=False)
check("fresh client sees login page", r.status_code == 200 and "/login" in r.text)

# 8. Short password rejected by the model.
r = client().post(BASE + "/login", json={"password": "short"}, headers=ORIGIN)
check("short password 422", r.status_code == 422)

print()
print("RESULT:", "ALL GREEN" if _fail == 0 else f"{_fail} FAILED")
sys.exit(1 if _fail else 0)
