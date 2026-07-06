"""P0 acceptance battery for the two-channel / two-stage-token registration flow.

Covers: covert command box preserved (admin/bypass dispatch, generic errors), invite
channel two-stage claim, application channel + manual review (approve=permanent /
reject=hard-delete-cascade), claim-token single-use + generic claim errors, /web/apply
has no command surface, pending_review usable-but-bounded, reaper reclaim + invite refund,
and the concurrent-claim race (exactly one activation).

Run:
    cd F:\\Projects\\VonishAgent\\account-service
    ..\\project\\backend\\.venv\\Scripts\\python.exe tests\\acceptance_registration.py
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_tmpdir = tempfile.mkdtemp(prefix="acct-reg-test-")
os.environ["ACCOUNT_DB_PATH"] = str(Path(_tmpdir) / "test.db")
os.environ["ACCOUNT_ADMIN_COMMAND"] = "open-sesame-admin"
os.environ["ACCOUNT_ADMIN_PASSWORD"] = "adm1n-p@ss-longer"
os.environ["ACCOUNT_BYPASS_COMMAND"] = "skip-invite-cmd"
os.environ["ACCOUNT_COOKIE_SECURE"] = "false"
os.environ["ACCOUNT_GATEWAY_BASE"] = "http://127.0.0.1:59999"
os.environ["ACCOUNT_CLAIM_TTL_MINUTES"] = "15"

from fastapi.testclient import TestClient  # noqa: E402

import deps  # noqa: E402
import service  # noqa: E402
import tokens  # noqa: E402
from db import SessionLocal  # noqa: E402
from main import app  # noqa: E402
from models import Application, InviteCode, User, VerificationToken  # noqa: E402

deps.limiter.enabled = False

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


def csrf_of(client) -> str:
    page = client.get("/web/claim")
    if page.status_code != 200:
        return ""
    m = re.search(r'var CSRF = "([^"]+)"', page.text)
    return m.group(1) if m else ""


def new_invite(admin, max_uses: int = 1) -> str:
    return admin.post("/admin/invites", json={"max_uses": max_uses}).json()["code"]


async def _run_async_checks(admin_cookies):
    """DB-level checks: concurrent-claim race + reaper refund."""
    global _passed

    # ── concurrent claim: two POSTs with the SAME cookie -> exactly one activates ──
    async with SessionLocal() as db:
        code = None
    # make an invite + a claiming user + token via the service layer directly
    async with SessionLocal() as db:
        inv = InviteCode(code="race-invite-xyz", max_uses=1, uses=0)
        db.add(inv)
        await db.commit()
    async with SessionLocal() as db:
        user, raw = await service.register_invite_claim(db, invite_code="race-invite-xyz")
        await db.commit()
        uid = user.id

    async def try_activate(uname):
        async with SessionLocal() as db:
            try:
                u = await service.activate_claim(db, raw_token=raw, username=uname, password=PW)
                await db.commit()
                return True
            except service.AuthError:
                await db.rollback()
                return False

    r1, r2 = await asyncio.gather(try_activate("racer_a"), try_activate("racer_b"))
    check("concurrent claim: exactly one activation", (r1 ^ r2), f"r1={r1} r2={r2}")
    async with SessionLocal() as db:
        u = await db.get(User, uid)
        check("race winner is active with a username", u.status == "active" and u.username in ("racer_a", "racer_b"))

    # ── reaper: abandoned claiming shell reaped + invite seat refunded ──
    import reaper
    async with SessionLocal() as db:
        inv = InviteCode(code="reap-invite-xyz", max_uses=1, uses=0)
        db.add(inv)
        await db.commit()
    async with SessionLocal() as db:
        user, raw2 = await service.register_invite_claim(db, invite_code="reap-invite-xyz")
        await db.commit()
        abandoned_uid = user.id
    # force the token to be expired
    async with SessionLocal() as db:
        inv = await db.get(InviteCode, "reap-invite-xyz")
        check("invite seat burned at Stage 1", inv.uses == 1)
        tok = (await db.execute(
            VerificationToken.__table__.select().where(VerificationToken.user_id == abandoned_uid)
        )).first()
        # expire it via ORM
        from sqlalchemy import update as _update
        from tokens import _now_naive
        from datetime import timedelta
        await db.execute(
            _update(VerificationToken).where(VerificationToken.user_id == abandoned_uid)
            .values(expires_at=_now_naive() - timedelta(minutes=1))
        )
        await db.commit()
    async with SessionLocal() as db:
        stats = await reaper.sweep(db)
    async with SessionLocal() as db:
        gone = await db.get(User, abandoned_uid)
        inv = await db.get(InviteCode, "reap-invite-xyz")
        check("reaper deleted the abandoned claiming shell", gone is None, str(stats))
        check("reaper refunded the invite seat", inv.uses == 0, f"uses={inv.uses}")

    # ── SECURITY FIX (HIGH-2/3): reaping an abandoned APPLICATION shell must NOT leave a
    #    phantom 'pending' Application (which would forever count against the ceiling) ──
    from sqlalchemy import func, update as _update2
    from datetime import timedelta as _td
    from tokens import _now_naive as _nowf
    async with SessionLocal() as db:
        before = await service.count_outstanding_applications(db)
    async with SessionLocal() as db:
        user, _raw = await service.submit_application(
            db, who_are_you="drive-by", relationship_to_developer="", how_did_you_hear="", other="")
        await db.commit()
        app_uid = user.id
    async with SessionLocal() as db:
        mid = await service.count_outstanding_applications(db)
        check("apply adds to outstanding ceiling", mid == before + 1, f"{before}->{mid}")
        await db.execute(
            _update2(VerificationToken).where(VerificationToken.user_id == app_uid)
            .values(expires_at=_nowf() - _td(minutes=1)))
        await db.commit()
    async with SessionLocal() as db:
        await reaper.sweep(db)
    async with SessionLocal() as db:
        after = await service.count_outstanding_applications(db)
        gone = await db.get(User, app_uid)
        abandoned = (await db.execute(
            Application.__table__.select().where(Application.user_id.is_(None), Application.status == "abandoned")
        )).first()
        check("reaper reaped the application shell", gone is None)
        check("HIGH-2/3: outstanding ceiling released (no phantom pending)", after == before, f"{before} vs {after}")
        check("HIGH-2/3: application row survives as 'abandoned' audit", abandoned is not None)


with TestClient(app) as admin, TestClient(app) as u1, TestClient(app) as u2, TestClient(app) as probe:
    # open the admin console via the covert command box
    r = admin.post("/web/register", json={"invite_code": ADMIN_CMD, "password": ADMIN_PW})
    check("covert box: admin cmd -> admin console", r.status_code == 200 and r.json().get("redirect") == "/admin", r.text)

    # ── covert box preserved: wrong admin pw == random invite (no oracle) ──
    r = probe.post("/web/register", json={"invite_code": ADMIN_CMD, "password": "nope-wrong-pass"})
    check("covert box: wrong admin pw -> generic invite_invalid", r.status_code == 400 and code_of(r) == "invite_invalid")
    probe.cookies.clear()
    r = probe.post("/web/register", json={"invite_code": "totally-random", "password": PW})
    check("covert box: random invite -> same generic invite_invalid", r.status_code == 400 and code_of(r) == "invite_invalid")

    # bypass command still builds a full active account directly (unchanged)
    r = u1.post("/web/register", json={"invite_code": BYPASS, "username": "owner1", "password": PW})
    check("bypass cmd -> direct active account (not two-stage)", r.status_code == 200 and r.json()["ok"] and "user" in r.json())
    u1.cookies.clear()

    # ── INVITE channel two-stage ──
    inv = new_invite(admin, 1)
    r = u1.post("/web/register", json={"invite_code": inv, "password": PW})
    check("invite Stage 1 -> redirect /web/claim + no user yet",
          r.status_code == 200 and r.json() == {"ok": True, "redirect": "/web/claim"}, r.text)
    # setup page renders with a live cookie
    page = u1.get("/web/claim")
    check("claim page renders with live cookie", page.status_code == 200 and "设定你的 Vonish 账号" in page.text)
    csrf = csrf_of(u1)
    r = u1.post("/web/claim", json={"username": "invite_user", "password": PW, "csrf": csrf})
    check("invite Stage 2 -> account active + /account", r.status_code == 200 and r.json().get("redirect") == "/account", r.text)
    sess = u1.get("/web/session").json()
    check("invite user status active", sess["status"] == "active" and sess["username"] == "invite_user", str(sess))

    # ── claim token is single-use: replay the same setup POST fails generically ──
    r = u1.post("/web/claim", json={"username": "invite_user2", "password": PW, "csrf": csrf})
    check("claim replay -> generic claim_invalid", r.status_code == 400 and code_of(r) == "claim_invalid", r.text)

    # ── no live claim cookie -> /web/claim 303 to / (no oracle) ──
    r = probe.get("/web/claim", follow_redirects=False)
    check("claim page w/o cookie -> 303 /", r.status_code == 303 and r.headers["location"] == "/")

    # ── APPLICATION channel: no invite/box field, get a token, pending review ──
    r = u2.post("/web/apply", json={"who_are_you": "a researcher", "relationship_to_developer": "none",
                                    "how_did_you_hear": "a talk", "other": "<script>x</script>"})
    check("apply Stage 1 -> same opaque redirect /web/claim",
          r.status_code == 200 and r.json() == {"ok": True, "redirect": "/web/claim"}, r.text)
    csrf = csrf_of(u2)
    r = u2.post("/web/claim", json={"username": "applicant1", "password": PW, "csrf": csrf})
    check("apply Stage 2 -> account /account", r.status_code == 200 and r.json().get("redirect") == "/account", r.text)
    sess = u2.get("/web/session").json()
    check("applicant is pending_review (usable-but-bounded)", sess["status"] == "pending_review", str(sess))
    # pending_review can log in
    r = probe.post("/web/login", json={"identifier": "applicant1", "password": PW})
    check("pending_review can log in", r.status_code == 200 and r.json()["ok"], r.text)
    probe.cookies.clear()

    # ── username collision at claim is generic + does NOT burn the token (retry works) ──
    inv2 = new_invite(admin, 1)
    r = probe.post("/web/register", json={"invite_code": inv2, "password": PW})
    csrf = csrf_of(probe)
    r = probe.post("/web/claim", json={"username": "invite_user", "password": PW, "csrf": csrf})  # taken
    check("claim taken-username -> generic claim_invalid", r.status_code == 400 and code_of(r) == "claim_invalid", r.text)
    r = probe.post("/web/claim", json={"username": "fresh_name_ok", "password": PW, "csrf": csrf})  # retry same cookie
    check("claim retry after collision succeeds (token not burned)", r.status_code == 200 and r.json().get("redirect") == "/account", r.text)
    probe.cookies.clear()

    # ── admin review queue: approve makes permanent; reject hard-deletes ──
    apps = admin.get("/admin/applications").json()
    check("review queue lists the pending application (textContent fields)",
          any(a["user"] and a["user"]["username"] == "applicant1" for a in apps), str(apps))
    app_id = [a for a in apps if a["user"] and a["user"]["username"] == "applicant1"][0]["id"]
    r = admin.post(f"/admin/applications/{app_id}/approve")
    check("approve -> user active (permanent)", r.status_code == 200 and r.json()["user"]["status"] == "active", r.text)
    # idempotent re-approve
    check("approve idempotent", admin.post(f"/admin/applications/{app_id}/approve").status_code == 200)

    # a second applicant to reject
    u3 = TestClient(app)
    u3.post("/web/apply", json={"who_are_you": "spam", "relationship_to_developer": "", "how_did_you_hear": "", "other": ""})
    csrf = csrf_of(u3)
    u3.post("/web/claim", json={"username": "rejectme", "password": PW, "csrf": csrf})
    apps = admin.get("/admin/applications", params={"status": "pending"}).json()
    rej_id = [a for a in apps if a["user"] and a["user"]["username"] == "rejectme"][0]["id"]
    r = admin.post(f"/admin/applications/{rej_id}/reject", json={"note": "not a fit"})
    check("reject -> ok", r.status_code == 200 and r.json()["ok"], r.text)
    # user gone, but the application record survives (rejected)
    r = probe.post("/web/login", json={"identifier": "rejectme", "password": PW})
    check("rejected user hard-deleted (login fails)", r.status_code == 401, r.text)
    probe.cookies.clear()
    rejected = [a for a in admin.get("/admin/applications", params={"status": "rejected"}).json() if a["id"] == rej_id]
    check("rejected application row survives as audit trail",
          len(rejected) == 1 and rejected[0]["user"] is None and rejected[0]["decision_note"] == "not a fit", str(rejected))

    # ── overview surfaces the new counters ──
    ov = admin.get("/admin/overview").json()
    check("overview exposes pending_review + applications", "pending_review" in ov["users"] and "pending" in ov["applications"], str(ov))

    # ── ACCOUNT MANAGEMENT (user-side) ──
    uacc = TestClient(app)
    invA = new_invite(admin, 1)
    uacc.post("/web/register", json={"invite_code": invA, "password": PW})
    uacc.post("/web/claim", json={"username": "acct_user", "password": PW, "csrf": csrf_of(uacc)})
    acc = uacc.get("/web/account").json()
    check("GET /web/account returns profile+quota+usage",
          acc["username"] == "acct_user" and "quota" in acc and "usage" in acc and acc["status"] == "active", str(acc))
    r = uacc.post("/web/account/username", json={"username": "acct_renamed"})
    check("user renames own account", r.status_code == 200 and r.json()["username"] == "acct_renamed", r.text)
    r = uacc.post("/web/account/username", json={"username": "acct_renamed!"})
    check("user rename rejects bad charset", r.status_code == 400, r.text)

    # ── ACCOUNT MANAGEMENT (admin-side) ──
    r = admin.post("/admin/users/batch-create", json={"count": 2})
    created = r.json()["created"]
    check("admin batch-create returns 2 accounts w/ temp passwords",
          r.status_code == 200 and len(created) == 2 and all(c.get("temp_password") for c in created), r.text)
    # a batch-created account can actually log in with its temp password
    r = probe.post("/web/login", json={"identifier": created[0]["username"], "password": created[0]["temp_password"]})
    check("batch-created account can log in", r.status_code == 200 and r.json()["ok"], r.text)
    probe.cookies.clear()
    cid = created[0]["id"]
    d = admin.get(f"/admin/users/{cid}").json()
    check("admin user detail has usage + recent_audit", "usage" in d and "recent_audit" in d, str(d)[:200])
    r = admin.post(f"/admin/users/{cid}/username", json={"username": "renamed_by_admin"})
    check("admin renames a user", r.status_code == 200 and r.json()["username"] == "renamed_by_admin", r.text)
    r = admin.post(f"/admin/users/{cid}/reset-password", json={"password": "NewTempPass99"})
    check("admin resets a user's password", r.status_code == 200 and r.json()["ok"], r.text)
    r = probe.post("/web/login", json={"identifier": "renamed_by_admin", "password": "NewTempPass99"})
    check("login works with admin-reset password", r.status_code == 200, r.text)
    probe.cookies.clear()
    r = admin.post("/admin/users/batch-delete", json={"user_ids": [c["id"] for c in created]})
    check("admin batch-delete removes them", r.status_code == 200 and r.json()["deleted"] == 2, r.text)
    check("deleted account cannot log in", probe.post("/web/login",
          json={"identifier": "renamed_by_admin", "password": "NewTempPass99"}).status_code == 401)
    probe.cookies.clear()

    # ── SECURITY FIX (HIGH-1): the invite rate limit must NOT 429 the covert command box ──
    import web as _web
    _web._invite_rl.clear()
    deps.limiter.enabled = True
    try:
        # 7 admin-command POSTs from one client all reach dispatch (never 429) — the covert
        # door is never rate-locked, because (a)/(b) return before path (c) counts.
        ok_cmd = all(
            probe.post("/web/register", json={"invite_code": ADMIN_CMD, "password": ADMIN_PW}).status_code == 200
            for _ in range(7)
        )
        check("HIGH-1: 7x admin cmd never 429 (covert door not DoS-able)", ok_cmd)
        probe.cookies.clear()
        # meanwhile the invite path (c) IS limited: after 5 bad invites, the 6th is 429
        codes = [probe.post("/web/register", json={"invite_code": f"bad-{i}", "password": PW}).status_code
                 for i in range(7)]
        check("HIGH-1: invite path (c) still rate-limited (429 after 5)", 429 in codes, str(codes))
        probe.cookies.clear()
    finally:
        deps.limiter.enabled = False
        _web._invite_rl.clear()

    # ── SECURITY FIX (MED-5/6): a non-ASCII csrf must yield the generic 400, never a 500 ──
    inv3 = new_invite(admin, 1)
    u5 = TestClient(app)
    u5.post("/web/register", json={"invite_code": inv3, "password": PW})
    u5.get("/web/claim")  # sets the csrf cookie
    r = u5.post("/web/claim", json={"username": "x_nonascii", "password": PW, "csrf": "密令注入試探"})
    check("MED-5/6: non-ASCII csrf -> generic 400 (no 500 oracle)",
          r.status_code == 400 and code_of(r) == "claim_invalid", f"{r.status_code} {r.text}")

    # ── async DB-level checks (race + reaper) ──
    asyncio.run(_run_async_checks(dict(admin.cookies)))

print(f"\nALL {_passed} CHECKS PASSED")
