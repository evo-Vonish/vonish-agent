"""P0 acceptance battery for the admin console (in-process TestClient).

Covers: secret-command dispatch (admin / bypass / generic failure), admin page +
session cookie, all admin endpoints, service flags enforcement across web + api,
invite lifecycle, user management (ban / credit / limit / role / force-logout),
gateway-balance degradation, audit trail, /service-status, admin logout.

Run:
    cd F:\\Projects\\VonishAgent\\account-service
    ..\\project\\backend\\.venv\\Scripts\\python.exe tests\\acceptance_admin.py
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# --- environment BEFORE any project import ----------------------------------
_tmpdir = tempfile.mkdtemp(prefix="acct-admin-test-")
os.environ["ACCOUNT_DB_PATH"] = str(Path(_tmpdir) / "test.db")
os.environ["ACCOUNT_ADMIN_COMMAND"] = "open-sesame-admin"
os.environ["ACCOUNT_ADMIN_PASSWORD"] = "adm1n-p@ss-longer"
os.environ["ACCOUNT_BYPASS_COMMAND"] = "skip-invite-cmd"
os.environ["ACCOUNT_COOKIE_SECURE"] = "false"  # TestClient speaks plain http
os.environ["ACCOUNT_GATEWAY_BASE"] = "http://127.0.0.1:59999"  # dead on purpose

from fastapi.testclient import TestClient  # noqa: E402

import deps  # noqa: E402
from main import app  # noqa: E402

deps.limiter.enabled = False  # the battery would trip 5/hour otherwise

ADMIN_CMD = os.environ["ACCOUNT_ADMIN_COMMAND"]
ADMIN_PW = os.environ["ACCOUNT_ADMIN_PASSWORD"]
BYPASS = os.environ["ACCOUNT_BYPASS_COMMAND"]
PW = "pw12345678"

_passed = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global _passed
    if cond:
        _passed += 1
        print(f"[PASS] {name}")
    else:
        print(f"[FAIL] {name}  {extra}")
        raise SystemExit(1)


def code_of(resp) -> str | None:
    try:
        detail = resp.json().get("detail")
        return detail.get("code") if isinstance(detail, dict) else detail
    except Exception:
        return None


def complete_claim(client, username: str, password: str):
    """Drive Stage 2 for a client that just received a claim cookie: GET the setup page,
    read the injected CSRF token, POST username+password to activate the account."""
    page = client.get("/web/claim")
    if page.status_code != 200:
        return page
    m = re.search(r'var CSRF = "([^"]+)"', page.text)
    csrf = m.group(1) if m else ""
    return client.post("/web/claim", json={"username": username, "password": password, "csrf": csrf})


with TestClient(app) as admin, TestClient(app) as alice, TestClient(app) as bob, TestClient(app) as probe:
    # ── 0. liveness ──────────────────────────────────────────────────────────
    check("health", admin.get("/health").json()["status"] == "ok")
    ss = admin.get("/service-status").json()
    check("service-status defaults", ss == {"api_service_enabled": True, "maintenance_mode": False})

    # ── 1. salted admin URL shows the gate (first-run setup, then login) ─────
    # The salt hides the PATH; the page itself is the setup/login gate. (Old
    # behavior was a covert 303->/; now the owner sets a password on first visit.)
    r = probe.get("/admin", follow_redirects=False)
    check("GET /admin w/o cookie + no pw -> first-run setup page",
          r.status_code == 200 and "首次设置" in r.text, r.text[:200])
    check("GET /admin/overview w/o cookie -> 401", probe.get("/admin/overview").status_code == 401)

    # ── 2. command dispatch ──────────────────────────────────────────────────
    r = probe.post("/web/register", json={"invite_code": ADMIN_CMD, "password": "wrong-pass-123"})
    check("admin cmd + wrong pw -> generic invite_invalid",
          r.status_code == 400 and code_of(r) == "invite_invalid", r.text)
    probe.cookies.clear()

    r = admin.post("/web/register", json={"invite_code": ADMIN_CMD, "password": ADMIN_PW})
    check("admin cmd + right pw -> redirect /admin",
          r.status_code == 200 and r.json().get("redirect") == "/admin", r.text)
    check("admin cookie set", "vonish_admin" in admin.cookies)

    r = admin.get("/admin")
    check("GET /admin with cookie -> console page", r.status_code == 200 and "管理台" in r.text)

    ov = admin.get("/admin/overview")
    check("overview", ov.status_code == 200 and set(ov.json()["flags"]) ==
          {"registration_enabled", "pending_intake_enabled", "login_enabled",
           "api_service_enabled", "maintenance_mode"}, ov.text)

    # bypass command: register alice with NO invite
    r = alice.post("/web/register", json={"invite_code": BYPASS, "username": "alice", "password": PW})
    check("bypass cmd registers without invite", r.status_code == 200 and r.json()["ok"], r.text)
    alice_id = r.json()["user"]["id"]

    # a random invite still fails generically
    r = probe.post("/web/register", json={"invite_code": "not-a-real-invite", "username": "mallory", "password": PW})
    check("random invite -> invite_invalid", r.status_code == 400 and code_of(r) == "invite_invalid", r.text)

    # ── 3. service flags enforcement ─────────────────────────────────────────
    r = admin.post("/admin/flags", json={"key": "registration_enabled", "value": False})
    check("flag set registration_enabled=false", r.status_code == 200 and r.json()["registration_enabled"] is False, r.text)

    r = probe.post("/api/auth/register", json={"invite_code": "x", "username": "nobody1", "password": PW})
    check("api register blocked by flag", r.status_code == 403 and code_of(r) == "registration_disabled", r.text)
    r = probe.post("/web/register", json={"invite_code": "x", "username": "nobody2", "password": PW})
    check("web register blocked by flag", r.status_code == 403 and code_of(r) == "registration_disabled", r.text)
    # ...but the secret commands ignore the flag
    r = probe.post("/web/register", json={"invite_code": ADMIN_CMD, "password": ADMIN_PW})
    check("admin cmd works while registration off", r.status_code == 200 and r.json().get("redirect") == "/admin", r.text)
    probe.cookies.clear()
    admin.post("/admin/flags", json={"key": "registration_enabled", "value": True})

    r = admin.post("/admin/flags", json={"key": "login_enabled", "value": False})
    check("flag set login_enabled=false", r.json()["login_enabled"] is False)
    r = probe.post("/api/auth/login", json={"identifier": "alice", "password": PW})
    check("api login blocked by flag", r.status_code == 403 and code_of(r) == "login_disabled", r.text)
    r = probe.post("/web/login", json={"identifier": "alice", "password": PW})
    check("web login blocked by flag", r.status_code == 403 and code_of(r) == "login_disabled", r.text)
    admin.post("/admin/flags", json={"key": "login_enabled", "value": True})

    r = admin.post("/admin/flags", json={"key": "maintenance_mode", "value": True})
    check("flag set maintenance_mode=true", r.json()["maintenance_mode"] is True)
    r = probe.post("/web/login", json={"identifier": "alice", "password": PW})
    check("maintenance blocks login (503)", r.status_code == 503 and code_of(r) == "maintenance", r.text)
    r = probe.post("/web/register", json={"invite_code": ADMIN_CMD, "password": ADMIN_PW})
    check("admin cmd survives maintenance", r.status_code == 200 and r.json().get("redirect") == "/admin", r.text)
    probe.cookies.clear()
    admin.post("/admin/flags", json={"key": "maintenance_mode", "value": False})

    r = admin.post("/admin/flags", json={"key": "nonsense", "value": True})
    check("unknown flag -> 400", r.status_code == 400)

    # ── 4. invite lifecycle ──────────────────────────────────────────────────
    r = admin.post("/admin/invites", json={"max_uses": 1})
    check("create invite", r.status_code == 200 and r.json()["active"], r.text)
    code1 = r.json()["code"]
    r = bob.post("/web/register", json={"invite_code": code1, "password": PW})
    check("invite register -> claim redirect (two-stage)",
          r.status_code == 200 and r.json().get("redirect") == "/web/claim", r.text)
    r = complete_claim(bob, "bob", PW)  # Stage 2: set username+password -> active
    check("bob completes claim -> account active", r.status_code == 200 and r.json().get("redirect") == "/account", r.text)
    r = probe.post("/web/register", json={"invite_code": code1, "password": PW})
    check("exhausted invite rejected", r.status_code == 400 and code_of(r) == "invite_invalid", r.text)

    r = admin.post("/admin/invites", json={"max_uses": 5})
    code2 = r.json()["code"]
    r = admin.post(f"/admin/invites/{code2}/revoke")
    check("revoke invite", r.status_code == 200 and r.json()["active"] is False, r.text)
    r = probe.post("/web/register", json={"invite_code": code2, "username": "carol", "password": PW})
    check("revoked invite rejected", r.status_code == 400 and code_of(r) == "invite_invalid", r.text)

    # ── 5. user management ───────────────────────────────────────────────────
    users = admin.get("/admin/users").json()
    check("users list contains alice+bob", {"alice", "bob"} <= {u["username"] for u in users})

    r = admin.post(f"/admin/users/{alice_id}/credit", json={"amount": 500})
    check("credit 500", r.status_code == 200 and r.json()["balance"] == 500, r.text)
    r = admin.post(f"/admin/users/{alice_id}/limit", json={"daily_limit": 100})
    check("set daily limit", r.status_code == 200 and r.json()["daily_limit"] == 100, r.text)
    row = [u for u in admin.get("/admin/users", params={"q": "alice"}).json() if u["id"] == alice_id][0]
    check("users list shows balance+limit", row["balance"] == 500 and row["daily_limit"] == 100)

    # ban: fresh session tokens die + login shows the ban to the rightful owner
    r = probe.post("/api/auth/login", json={"identifier": "alice", "password": PW})
    check("alice api login ok", r.status_code == 200, r.text)
    refresh_pre_ban = r.json()["refresh_token"]
    r = admin.post(f"/admin/users/{alice_id}/status", json={"status": "disabled"})
    check("ban alice", r.status_code == 200 and r.json()["status"] == "disabled", r.text)
    r = probe.post("/api/auth/login", json={"identifier": "alice", "password": PW})
    check("banned login -> account_disabled", r.status_code == 401 and code_of(r) == "account_disabled", r.text)
    r = probe.post("/api/auth/refresh", json={"refresh_token": refresh_pre_ban})
    check("ban revoked existing refresh", r.status_code == 401, r.text)
    r = admin.post(f"/admin/users/{alice_id}/status", json={"status": "active"})
    check("unban alice", r.json()["status"] == "active")

    r = admin.post(f"/admin/users/{alice_id}/role", json={"role": "admin"})
    check("promote role", r.json()["role"] == "admin")
    admin.post(f"/admin/users/{alice_id}/role", json={"role": "user"})

    r = probe.post("/api/auth/login", json={"identifier": "alice", "password": PW})
    refresh2 = r.json()["refresh_token"]
    r = admin.post(f"/admin/users/{alice_id}/logout")
    check("force logout", r.status_code == 200 and r.json()["revoked"] >= 1, r.text)
    r = probe.post("/api/auth/refresh", json={"refresh_token": refresh2})
    check("forced-out refresh dead", r.status_code == 401, r.text)

    check("bad status value -> 400", admin.post(f"/admin/users/{alice_id}/status", json={"status": "zombie"}).status_code == 400)
    check("missing user -> 404", admin.post("/admin/users/nope/credit", json={"amount": 5}).status_code == 404)

    # ── 6. balances degrade gracefully (gateway is a dead port) ─────────────
    r = admin.get("/admin/balances")
    check("balances never 500", r.status_code == 200 and "error" in r.json()["balance"], r.text)

    # ── 7. audit trail ───────────────────────────────────────────────────────
    events = {a["event"] for a in admin.get("/admin/audit", params={"limit": 500}).json()}
    expected = {"admin.login", "admin.login.fail", "admin.flag.set", "register.bypass",
                "admin.user.credit", "admin.user.status", "admin.invite.create"}
    check("audit has all key events", expected <= events, f"missing: {expected - events}")

    # ── 8. /service-status reflects the kill switch ─────────────────────────
    admin.post("/admin/flags", json={"key": "api_service_enabled", "value": False})
    check("service-status flips off", admin.get("/service-status").json()["api_service_enabled"] is False)
    admin.post("/admin/flags", json={"key": "api_service_enabled", "value": True})
    check("service-status flips on", admin.get("/service-status").json()["api_service_enabled"] is True)

    # ── 9. admin logout ──────────────────────────────────────────────────────
    r = admin.post("/admin/logout")
    check("admin logout", r.status_code == 200 and r.json()["ok"])
    check("console gone after logout", admin.get("/admin/overview").status_code == 401)
    # After logout the admin cookie is cleared, so the salted URL falls back to the
    # gate (here: first-run setup, since this battery uses the covert-box password,
    # not the DB-stored one) — no longer the console.
    r = admin.get("/admin", follow_redirects=False)
    check("console page gone after logout (gate, not console)",
          r.status_code == 200 and "首次设置" in r.text)

print(f"\nALL {_passed} CHECKS PASSED")
