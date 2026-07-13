"""Acceptance for the first-run admin-password flow (in-process TestClient).

Covers: salted URL shows SETUP before a password exists, /setup sets it (first-run
only, refuses a second time), the URL then shows LOGIN, wrong password 401s + right
password grants the console, bad-origin CSRF is refused.

Run:
    cd F:\\Projects\\VonishAgent\\account-service
    ..\\project\\backend\\.venv\\Scripts\\python.exe tests\\acceptance_admin_password.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_tmpdir = tempfile.mkdtemp(prefix="acct-adminpw-test-")
os.environ["ACCOUNT_DB_PATH"] = str(Path(_tmpdir) / "test.db")
os.environ["ACCOUNT_ADMIN_PATH"] = "/admin-testsalt99"
os.environ["ACCOUNT_COOKIE_SECURE"] = "false"
os.environ["ACCOUNT_PUBLIC_ORIGIN"] = "http://testserver"  # match TestClient's Origin

from fastapi.testclient import TestClient  # noqa: E402

import deps  # noqa: E402
from config import CONFIG  # noqa: E402
from main import app  # noqa: E402

deps.limiter.enabled = False

BASE = CONFIG.admin_path
ORIGIN = {"Origin": "http://testserver", "Referer": "http://testserver/"}
_fail = 0


def check(name: str, ok: bool) -> None:
    global _fail
    print(("  OK  " if ok else " FAIL ") + name)
    if not ok:
        _fail += 1


# Create tables once via the app lifespan (init_db runs on startup).
import asyncio  # noqa: E402
from db import init_db  # noqa: E402

asyncio.run(init_db())


# fresh client per scenario so admin cookies don't bleed
def client() -> TestClient:
    return TestClient(app)


# 1. Before any password: the salted URL shows the SETUP page (200, not a redirect).
c = client()
r = c.get(BASE, follow_redirects=False)
check("salted URL 200 (not covert redirect) before setup", r.status_code == 200)
check("shows first-run SETUP page", "首次设置" in r.text and "/setup" in r.text)

# 2. /setup with a bad origin is CSRF-refused.
r = c.post(BASE + "/setup", json={"password": "s3cret-admin-pw"}, headers={"Origin": "http://evil.example"})
check("setup rejects cross-origin (CSRF)", r.status_code in (400, 403))

# 3. /setup first-run sets the password + grants an admin cookie.
r = c.post(BASE + "/setup", json={"password": "s3cret-admin-pw"}, headers=ORIGIN)
check("setup ok", r.status_code == 200 and r.json().get("redirect") == BASE)
check("setup set admin cookie", CONFIG.admin_cookie_name in r.cookies)

# 4. With that cookie the salted URL now renders the CONSOLE.
r = c.get(BASE, follow_redirects=False)
check("console renders with admin cookie", r.status_code == 200 and "管理台" in r.text and "首次设置" not in r.text)

# 5. A FRESH client (no cookie) now sees the LOGIN page (password already set).
c2 = client()
r = c2.get(BASE, follow_redirects=False)
check("shows LOGIN page after password set", r.status_code == 200 and "/login" in r.text and "首次设置" not in r.text)

# 6. /setup a SECOND time is refused (no silent reset).
r = c2.post(BASE + "/setup", json={"password": "another-pw-xxxx"}, headers=ORIGIN)
check("second setup refused (409)", r.status_code == 409)

# 7. Wrong password 401s; right password grants console.
r = c2.post(BASE + "/login", json={"password": "wrong-password-1"}, headers=ORIGIN)
check("wrong password 401", r.status_code == 401)
r = c2.post(BASE + "/login", json={"password": "s3cret-admin-pw"}, headers=ORIGIN)
check("right password ok + cookie", r.status_code == 200 and CONFIG.admin_cookie_name in r.cookies)
r = c2.get(BASE, follow_redirects=False)
check("console after login", r.status_code == 200 and "首次设置" not in r.text)

# 8. Short password rejected by the model.
r = client().post(BASE + "/login", json={"password": "short"}, headers=ORIGIN)
check("short password 422", r.status_code == 422)

# 9. The plain /admin still 404s for the anonymous (covert jump unchanged).
r = client().get("/admin", follow_redirects=False)
check("/admin still 404 for anon", r.status_code == 404)

print()
print("RESULT:", "ALL GREEN" if _fail == 0 else f"{_fail} FAILED")
sys.exit(1 if _fail else 0)
