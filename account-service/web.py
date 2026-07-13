"""Website: page shells + cookie-based session endpoints + OAuth consent.

Browser sessions use an httpOnly + Secure + SameSite cookie (JS can't read the
token → XSS can't steal it; SameSite mitigates CSRF). The desktop client keeps
using the Bearer JSON API in api.py.
"""

from __future__ import annotations

import re
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import billing
import flags
import service
import tokens
from config import CONFIG
from csrf import enforce_origin
from db import get_db
from deps import client_ip, limiter
from models import AuditLog, ServiceFlag, User
from pages import ACCOUNT_PAGE, ADMIN_PAGE, AUTHORIZE_PAGE, LOGIN_PAGE
from security import hash_password, verify_password
from tokens import (
    TokenError,
    decode_access_token,
    decode_admin_session,
    sign_admin_session,
    sign_web_session,
)

router = APIRouter()

# Stage-2 username charset (min/max also enforced by Pydantic on the request model).
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")

# Designed setup page (Stage 2 of the two-stage registration). It is server-rendered by
# GET /web/claim ONLY when a live claim cookie is present, with a fresh CSRF token
# injected at __CSRF__. Same design system as pages.py (dark #17181B / amber #E3A455).
_SETUP_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>设定你的 Vonish 账号</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Noto+Sans+SC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#17181B;color:#EAE5DA;min-height:100vh;display:flex;align-items:center;justify-content:center;
  font-family:'Space Grotesk','Noto Sans SC','PingFang SC',-apple-system,'Microsoft YaHei',sans-serif}
.mono{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace}
input,button{font-family:inherit}
input::placeholder{color:inherit;opacity:.35}
@media (prefers-reduced-motion:reduce){*{animation:none !important}}
@keyframes vnDrift{0%{background-position:0 0}100%{background-position:120px -120px}}
@keyframes vnBreathe{0%,100%{transform:scale(1);opacity:.65}50%{transform:scale(1.06);opacity:1}}
@keyframes vnPulse{0%,100%{opacity:.25}50%{opacity:1}}
.bgGrid{position:fixed;inset:-140px;background:repeating-linear-gradient(0deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(90deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(0deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px),repeating-linear-gradient(90deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px);animation:vnDrift 7.5s linear infinite;pointer-events:none}
.bgGlow{position:fixed;left:-280px;top:-400px;width:1150px;height:900px;border-radius:50%;background:radial-gradient(closest-side,rgba(227,164,85,0.06),transparent 72%);animation:vnBreathe 5s ease-in-out infinite;pointer-events:none}
.card{position:relative;z-index:2;width:100%;max-width:420px;margin:20px;background:#101113;
  border:1px solid rgba(235,230,220,0.09);border-radius:16px;padding:38px 42px 30px}
.inp{width:100%;height:44px;padding:0 14px;background:rgba(235,230,220,0.05);
  border:1px solid rgba(235,230,220,0.1);border-radius:10px;color:#EAE5DA;font-size:13.5px;outline:none}
.inp:focus{border-color:rgba(227,164,85,0.65);box-shadow:0 0 0 3px rgba(227,164,85,0.14)}
.lbl{font-size:12px;letter-spacing:.5px;color:#8B8578}
.btn{width:100%;height:46px;border:none;border-radius:10px;background:#E3A455;color:#241708;
  font-size:14px;font-weight:600;letter-spacing:.5px;cursor:pointer}
.btn:hover{background:#F0B96B}
.btn:active{transform:scale(.99)}
.btn:disabled{opacity:.55;cursor:default}
.ferr{font-size:11.5px;color:#FF6B7D;min-height:16px;margin-top:10px}
a{color:#E3A455;text-decoration:none}
</style>
</head>
<body>
<div class="bgGrid"></div>
<div class="bgGlow"></div>
<main class="card">
  <div style="display:flex;align-items:center;gap:10px">
    <span style="width:10px;height:10px;background:#E3A455;transform:rotate(45deg);border-radius:2px"></span>
    <span style="font-size:15px;font-weight:600;letter-spacing:.3px">Vonish</span>
    <span class="mono" style="font-size:11.5px;color:#6E6960;letter-spacing:1px">agent</span>
  </div>
  <div style="margin-top:30px;font-size:22px;font-weight:600">设定你的 Vonish 账号</div>
  <div style="margin-top:9px;font-size:13px;color:#8B8578">第 2 步 · 设置用户名与密码，完成注册</div>
  <form id="f" onsubmit="event.preventDefault();go();" style="margin-top:26px;display:flex;flex-direction:column;gap:16px">
    <div>
      <div class="lbl">用户名</div>
      <input id="u" class="inp" style="margin-top:8px" autocomplete="username" placeholder="3-64 位 字母/数字/_.-">
    </div>
    <div>
      <div class="lbl">登录密码</div>
      <input id="p" class="inp" style="margin-top:8px" type="password" autocomplete="new-password" placeholder="至少 8 位">
    </div>
    <button id="b" class="btn" type="submit" style="margin-top:4px">完成注册</button>
  </form>
  <p id="msg" class="ferr" role="status"></p>
  <div id="restart" style="display:none;font-size:12px;margin-top:2px"><a href="/">← 返回重新开始</a></div>
  <div class="mono" style="margin-top:26px;border-top:1px solid rgba(235,230,220,0.08);padding-top:14px;display:flex;justify-content:space-between;font-size:10px;color:#6E6960">
    <span>account.vonish.dev · 已加密</span>
    <span style="display:flex;align-items:center;gap:6px"><span style="width:5px;height:5px;border-radius:50%;background:#E3A455;animation:vnPulse 3s ease-in-out infinite"></span>会话受保护</span>
  </div>
</main>
<script>
  var CSRF = "__CSRF__";
  function say(t, showRestart){
    document.getElementById('msg').textContent = t || '';
    document.getElementById('restart').style.display = showRestart ? 'block' : 'none';
  }
  async function go(){
    var u = document.getElementById('u').value.trim();
    var p = document.getElementById('p').value;
    if(!/^[A-Za-z0-9_.-]{3,64}$/.test(u)){ say('用户名需为 3-64 位字母/数字/_.-'); return; }
    if(p.length < 8){ say('密码至少 8 位'); return; }
    var b = document.getElementById('b'); b.disabled = true; say('');
    try{
      var r = await fetch('/web/claim', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({username: u, password: p, csrf: CSRF})});
      if(!r.ok){
        var d = null; try{ d = await r.json(); }catch(e){}
        var code = d && d.detail && d.detail.code;
        say('无法完成设定，请重新开始', true);
        b.disabled = false;
        return;
      }
      var d2 = await r.json();
      location.href = d2.redirect || '/account';
    }catch(e){ say('网络异常，请重试'); b.disabled = false; }
  }
</script>
</body></html>"""


def _set_session(response: Response, user_id: str) -> None:
    response.set_cookie(
        CONFIG.cookie_name, sign_web_session(user_id),
        max_age=CONFIG.web_session_hours * 3600,
        httponly=True, secure=CONFIG.cookie_secure, samesite=CONFIG.cookie_samesite, path="/",
    )


# ── claim (Stage-1 -> Stage-2 handoff) cookies: dedicated, one-time, strict ──────
def _set_claim_cookie(response: Response, raw: str) -> None:
    """One-time claim token cookie: httpOnly (JS can't read it) + SameSite=strict (never
    sent on a cross-site nav → blocks account-takeover-at-birth) + path-scoped to
    /web/claim (never attached to any other route) + max_age == server TTL."""
    response.set_cookie(
        CONFIG.claim_cookie_name, raw,
        max_age=CONFIG.claim_ttl_minutes * 60,
        httponly=True, secure=CONFIG.cookie_secure, samesite="strict", path="/web/claim",
    )


def _clear_claim_cookie(response: Response) -> None:
    response.delete_cookie(CONFIG.claim_cookie_name, path="/web/claim")


def _clear_claim_csrf_cookie(response: Response) -> None:
    response.delete_cookie(CONFIG.claim_csrf_cookie_name, path="/web/claim")


# ── invite-registration rate limit (path (c) ONLY) ──────────────────────────────
# The 5/hour invite limit must NOT be a decorator on web_register: slowapi charges
# the per-IP bucket BEFORE the handler body, which would let ordinary registration
# traffic (or a probe) exhaust the bucket and 429 the covert admin command — DoS-ing
# the admin's only door AND turning an exhausted box into a distinguishable 429 (not
# the uniform 400 invite_invalid). So a matched admin/bypass command must return
# BEFORE any counting. We instead count per-IP in-process, only inside path (c).
# (account-service runs single-process alongside its SQLite DB, so an in-process
# fixed window is sufficient; revisit if it ever runs multi-worker.)
_INVITE_RL_MAX = 5
_INVITE_RL_WINDOW = 3600.0
_invite_rl: dict[str, list[float]] = {}


def _invite_rate_limited(ip: str | None) -> bool:
    if not limiter.enabled:  # honor the single global rate-limit switch (also lets tests disable it)
        return False
    key = ip or "?"
    now = time.monotonic()
    bucket = [t for t in _invite_rl.get(key, []) if now - t < _INVITE_RL_WINDOW]
    if len(bucket) >= _INVITE_RL_MAX:
        _invite_rl[key] = bucket
        return True
    bucket.append(now)
    _invite_rl[key] = bucket
    if len(_invite_rl) > 4096:  # bound memory: drop any now-empty buckets
        for k in [k for k, v in _invite_rl.items() if not v]:
            _invite_rl.pop(k, None)
    return False


def _csrf_ok(a: str, b: str) -> bool:
    """Constant-time double-submit compare that is TOTAL over all inputs.

    secrets.compare_digest raises TypeError on a non-ASCII str; encoding both sides to
    UTF-8 bytes makes it never raise (a non-ASCII csrf simply mismatches), so a hostile
    csrf value returns the uniform generic 400 instead of a 500 that would be an oracle.
    """
    if not a or not b:
        return False
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _clear_session(response: Response) -> None:
    response.delete_cookie(CONFIG.cookie_name, path="/")


def _set_admin_session(response: Response) -> None:
    # samesite=strict (stricter than the user cookie): the admin console is never
    # a cross-site navigation target, so give the cookie zero cross-site surface.
    response.set_cookie(
        CONFIG.admin_cookie_name, sign_admin_session(),
        max_age=CONFIG.admin_session_hours * 3600,
        httponly=True, secure=CONFIG.cookie_secure, samesite="strict", path="/",
    )


def _clear_admin(response: Response) -> None:
    response.delete_cookie(CONFIG.admin_cookie_name, path="/")


def _matches(supplied: str, configured: str) -> bool:
    """Constant-time compare that treats an EMPTY configured value as disabled."""
    if not configured:
        return False
    return secrets.compare_digest(supplied.encode("utf-8"), configured.encode("utf-8"))


async def get_web_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    token = request.cookies.get(CONFIG.cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="not logged in")
    try:
        claims = decode_access_token(token)
    except TokenError:
        raise HTTPException(status_code=401, detail="session expired")
    uid = claims.get("sub")
    user = (
        (await db.execute(select(User).where(User.id == uid))).scalar_one_or_none() if uid else None
    )
    # allowlist: active + pending_review (usable-but-bounded) hold sessions; disabled
    # and claiming (pre-activation shell) never do.
    if user is None or user.status not in ("active", "pending_review"):
        raise HTTPException(status_code=401, detail="invalid session")
    return user


# ── page shells ──────────────────────────────────────────────────────────────
@router.get("/", response_class=HTMLResponse)
async def page_login():
    return LOGIN_PAGE


@router.get("/authorize", response_class=HTMLResponse)
async def page_authorize():
    return AUTHORIZE_PAGE


@router.get("/account", response_class=HTMLResponse)
async def page_account():
    return ACCOUNT_PAGE


# ── admin password (first-run set + login) ──────────────────────────────────
# The admin console is gated by a password the OWNER sets on first visit, stored
# Argon2id-hashed in the ServiceFlag KV table (survives redeploys; never in an
# env var or the code). The salted URL stays the covert entry; the password is
# the second factor. The legacy covert register-box command is left untouched as
# an independent break-glass door.
_ADMIN_PW_FLAG = "admin_password_hash"


async def _admin_password_hash(db: AsyncSession) -> str | None:
    row = await db.get(ServiceFlag, _ADMIN_PW_FLAG)
    return (row.value or None) if row else None


async def _set_admin_password_hash(db: AsyncSession, hashed: str) -> None:
    row = await db.get(ServiceFlag, _ADMIN_PW_FLAG)
    if row is None:
        db.add(ServiceFlag(key=_ADMIN_PW_FLAG, value=hashed))
    else:
        row.value = hashed


# In-process brute-force guard on the admin login (Argon2 is already slow; this
# caps attempts per IP as defence-in-depth). Mirrors _invite_rate_limited.
_ADMIN_LOGIN_RL_MAX = 8
_ADMIN_LOGIN_RL_WINDOW = 900.0
_admin_login_rl: dict[str, list[float]] = {}


def _admin_login_rate_limited(ip: str | None) -> bool:
    if not limiter.enabled:
        return False
    key = ip or "?"
    now = time.monotonic()
    bucket = [t for t in _admin_login_rl.get(key, []) if now - t < _ADMIN_LOGIN_RL_WINDOW]
    if len(bucket) >= _ADMIN_LOGIN_RL_MAX:
        _admin_login_rl[key] = bucket
        return True
    bucket.append(now)
    _admin_login_rl[key] = bucket
    return False


# ── ADMIN FIRST-RUN SETUP PAGE (phase-2 removable: delete this constant + the
#    /setup handler + the "not hash → setup" branch in page_admin once the owner
#    has set the password) ─────────────────────────────────────────────────────
_ADMIN_SETUP_PAGE = """<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>首次设置 · 管理台</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#17181B;color:#EAE5DA;
 font-family:'Space Grotesk','Noto Sans SC','PingFang SC',-apple-system,'Microsoft YaHei',sans-serif}
.card{width:min(92vw,372px);background:#101113;border:1px solid rgba(235,230,220,.09);border-radius:16px;padding:34px 30px}
.gem{width:11px;height:11px;background:#E3A455;transform:rotate(45deg);border-radius:2px;margin-bottom:18px}
h1{margin:0 0 6px;font-size:19px;font-weight:600}
.sub{margin:0 0 22px;font-size:13px;line-height:1.55;color:#8B8578}
.inp{width:100%;height:46px;padding:0 14px;margin-top:10px;background:rgba(235,230,220,.05);
 border:1px solid rgba(235,230,220,.1);border-radius:11px;color:#EAE5DA;font-size:14px;outline:none;font-family:inherit}
.inp:first-of-type{margin-top:0}
.inp:focus{border-color:rgba(227,164,85,.65);box-shadow:0 0 0 3px rgba(227,164,85,.14)}
.btn{width:100%;height:46px;margin-top:16px;border:none;border-radius:11px;background:#E3A455;color:#241708;
 font-size:14px;font-weight:600;cursor:pointer;font-family:inherit}
.btn:hover{background:#F0B96B}.btn:disabled{opacity:.6;cursor:default}
.err{min-height:18px;margin-top:10px;font-size:12.5px;color:#FF6B7D}
</style></head><body>
<form class="card" onsubmit="return go(event)">
 <div class="gem"></div>
 <h1>首次设置</h1>
 <p class="sub">为管理台设定一个访问密码（至少 8 位）。请妥善保存 —— 之后每次凭此密码进入。</p>
 <input class="inp" id="pw" type="password" placeholder="设定密码" autocomplete="new-password" autofocus>
 <input class="inp" id="pw2" type="password" placeholder="再次输入">
 <button class="btn" id="b" type="submit">设定并进入</button>
 <div class="err" id="e"></div>
</form>
<script>
var BASE="__ADMIN_BASE__";
async function go(ev){ev.preventDefault();var b=document.getElementById('b'),e=document.getElementById('e');
 var pw=document.getElementById('pw').value,p2=document.getElementById('pw2').value;e.textContent='';
 if(pw.length<8){e.textContent='密码至少 8 位';return false}
 if(pw!==p2){e.textContent='两次输入不一致';return false}
 b.disabled=true;
 try{var r=await fetch(BASE+'/setup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:pw})});
  var d=null;try{d=await r.json()}catch(_){}
  if(!r.ok){e.textContent=(d&&d.detail&&d.detail.message)||'设置失败，请重试';b.disabled=false;return false}
  location.href=(d&&d.redirect)||BASE;
 }catch(_){e.textContent='网络异常，请重试';b.disabled=false}
 return false}
</script></body></html>"""


_ADMIN_LOGIN_PAGE = """<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>管理台 · Vonish</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#17181B;color:#EAE5DA;
 font-family:'Space Grotesk','Noto Sans SC','PingFang SC',-apple-system,'Microsoft YaHei',sans-serif}
.card{width:min(92vw,360px);background:#101113;border:1px solid rgba(235,230,220,.09);border-radius:16px;padding:34px 30px}
.gem{width:11px;height:11px;background:#E3A455;transform:rotate(45deg);border-radius:2px;margin-bottom:18px}
h1{margin:0 0 6px;font-size:19px;font-weight:600}
.sub{margin:0 0 22px;font-size:13px;color:#8B8578}
.inp{width:100%;height:46px;padding:0 14px;background:rgba(235,230,220,.05);border:1px solid rgba(235,230,220,.1);
 border-radius:11px;color:#EAE5DA;font-size:14px;outline:none;font-family:inherit}
.inp:focus{border-color:rgba(227,164,85,.65);box-shadow:0 0 0 3px rgba(227,164,85,.14)}
.btn{width:100%;height:46px;margin-top:14px;border:none;border-radius:11px;background:#E3A455;color:#241708;
 font-size:14px;font-weight:600;cursor:pointer;font-family:inherit}
.btn:hover{background:#F0B96B}.btn:disabled{opacity:.6;cursor:default}
.err{min-height:18px;margin-top:10px;font-size:12.5px;color:#FF6B7D}
</style></head><body>
<form class="card" onsubmit="return go(event)">
 <div class="gem"></div>
 <h1>管理台</h1>
 <p class="sub">输入管理员密码以继续。</p>
 <input class="inp" id="pw" type="password" placeholder="管理员密码" autocomplete="current-password" autofocus>
 <button class="btn" id="b" type="submit">进入</button>
 <div class="err" id="e"></div>
</form>
<script>
var BASE="__ADMIN_BASE__";
async function go(ev){ev.preventDefault();var b=document.getElementById('b'),e=document.getElementById('e');
 var pw=document.getElementById('pw').value;e.textContent='';if(!pw){e.textContent='请输入密码';return false}
 b.disabled=true;
 try{var r=await fetch(BASE+'/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:pw})});
  var d=null;try{d=await r.json()}catch(_){}
  if(!r.ok){e.textContent=(d&&d.detail&&d.detail.message)||'密码错误';b.disabled=false;return false}
  location.href=(d&&d.redirect)||BASE;
 }catch(_){e.textContent='网络异常，请重试';b.disabled=false}
 return false}
</script></body></html>"""


class AdminPasswordReq(BaseModel):
    password: str = Field(min_length=8, max_length=128)


@router.get(CONFIG.admin_path)
async def page_admin(request: Request, db: AsyncSession = Depends(get_db)):
    """Admin console at the SALTED CONFIG.admin_path. With a valid admin cookie it
    renders the console. Otherwise the salted URL shows the admin gate directly:
    the first-run SETUP page until the owner sets a password, then the LOGIN page.
    (The path itself stays unguessable — the salt is what hides it; the password
    is the gate once you have the URL.)"""
    token = request.cookies.get(CONFIG.admin_cookie_name)
    if token:
        try:
            decode_admin_session(token)
            return HTMLResponse(ADMIN_PAGE.replace("__ADMIN_BASE__", CONFIG.admin_path))
        except TokenError:
            pass
    # ── ADMIN FIRST-RUN SETUP branch (phase-2 removable) ──
    if not await _admin_password_hash(db):
        return HTMLResponse(_ADMIN_SETUP_PAGE.replace("__ADMIN_BASE__", CONFIG.admin_path))
    # ── end setup branch ──
    return HTMLResponse(_ADMIN_LOGIN_PAGE.replace("__ADMIN_BASE__", CONFIG.admin_path))


# ── ADMIN FIRST-RUN SETUP endpoint (phase-2 removable) ──
@router.post(CONFIG.admin_path + "/setup", dependencies=[Depends(enforce_origin)])
async def admin_setup(
    request: Request,
    body: AdminPasswordReq,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """First-run ONLY: set the admin password. Refuses once one already exists, so
    it can never silently reset an existing password (the whole point of removing
    this handler in phase 2 is belt-and-suspenders on top of that refusal)."""
    if await _admin_password_hash(db):
        raise HTTPException(
            status_code=409,
            detail={"code": "already_set", "message": "管理密码已设置"},
        )
    await _set_admin_password_hash(db, hash_password(body.password))
    db.add(AuditLog(event="admin.password.set", ip=client_ip(request),
                    user_agent=request.headers.get("user-agent")))
    await db.commit()
    _set_admin_session(response)
    return {"ok": True, "redirect": CONFIG.admin_path}
# ── end setup endpoint ──


@router.post(CONFIG.admin_path + "/login", dependencies=[Depends(enforce_origin)])
async def admin_login(
    request: Request,
    body: AdminPasswordReq,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Verify the admin password and grant an admin-console session cookie."""
    ip = client_ip(request)
    ua = request.headers.get("user-agent")
    if _admin_login_rate_limited(ip):
        raise HTTPException(
            status_code=429,
            detail={"code": "too_many", "message": "尝试过于频繁，请稍后再试"},
        )
    stored = await _admin_password_hash(db)
    if not stored or not verify_password(body.password, stored):
        db.add(AuditLog(event="admin.login.fail", ip=ip, user_agent=ua))
        await db.commit()
        raise HTTPException(status_code=401, detail={"code": "bad", "message": "密码错误"})
    db.add(AuditLog(event="admin.login", ip=ip, user_agent=ua))
    await db.commit()
    _set_admin_session(response)
    return {"ok": True, "redirect": CONFIG.admin_path}


@router.get("/admin")
async def admin_jump(request: Request, db: AsyncSession = Depends(get_db)):
    """Convenience door for logged-in admins: /admin -> the salted console.

    A web session whose user is role=admin AND status=active is granted an
    admin-console session and bounced to CONFIG.admin_path. Anyone else —
    anonymous, expired session, or a non-admin account — gets the exact same
    404 an unknown path returns, so this route leaks nothing about the
    console's existence and the salted path stays undiscoverable by probing.
    The covert register-box door (path (a) in web_register) is untouched and
    remains the fallback that works even with user login switched off.
    """
    # Already holding a valid admin-console session → straight through.
    admin_token = request.cookies.get(CONFIG.admin_cookie_name)
    if admin_token:
        try:
            decode_admin_session(admin_token)
            return RedirectResponse(CONFIG.admin_path, status_code=303)
        except TokenError:
            pass
    token = request.cookies.get(CONFIG.cookie_name)
    if token:
        try:
            claims: dict | None = decode_access_token(token)
        except TokenError:
            claims = None
        uid = claims.get("sub") if claims else None
        user = (
            (await db.execute(select(User).where(User.id == uid))).scalar_one_or_none() if uid else None
        )
        if user is not None and user.role == "admin" and user.status == "active":
            db.add(AuditLog(event="admin.login.role", user_id=user.id,
                            ip=client_ip(request), user_agent=request.headers.get("user-agent")))
            await db.commit()
            response = RedirectResponse(CONFIG.admin_path, status_code=303)
            _set_admin_session(response)
            return response
    # Uniform 404 — byte-identical to FastAPI's unknown-route response.
    raise HTTPException(status_code=404, detail="Not Found")


# ── cookie session endpoints ─────────────────────────────────────────────────
class WebRegister(BaseModel):
    invite_code: str
    username: str | None = Field(default=None, min_length=3, max_length=64)
    email: str | None = None
    password: str = Field(min_length=8, max_length=128)


@router.post("/web/register", dependencies=[Depends(enforce_origin)])
async def web_register(request: Request, body: WebRegister, response: Response,
                       db: AsyncSession = Depends(get_db)):
    """Register — but the invite box is secretly a command line.

    Dispatch happens BEFORE the service flags are consulted, so the admin can
    always reach the console even with registration/login switched off. Every
    failure exits through the same generic invite_invalid error, so probing the
    box cannot distinguish a wrong invite from a wrong command from a right
    command with a wrong password.
    """
    box = body.invite_code.strip()
    ip = client_ip(request)  # real client IP behind the proxy (rate limit + audit)
    ua = request.headers.get("user-agent")

    # (a) admin command in the box + admin password in the password field.
    if _matches(box, CONFIG.admin_command):
        if _matches(body.password, CONFIG.admin_password):
            db.add(AuditLog(event="admin.login", ip=ip, user_agent=ua))
            await db.commit()
            _set_admin_session(response)
            return {"ok": True, "redirect": CONFIG.admin_path}
        # Right command, wrong password: someone knows the command — audit it,
        # but answer exactly like a bad invite code.
        db.add(AuditLog(event="admin.login.fail", ip=ip, user_agent=ua))
        await db.commit()
        raise HTTPException(
            status_code=400,
            detail={"code": "invite_invalid", "message": "invalid or exhausted invite code"},
        )

    # (b) bypass command: register WITHOUT an invite (owner secret; ignores flags).
    if _matches(box, CONFIG.bypass_command):
        try:
            user = await service.register_user_no_invite(
                db, username=body.username, email=body.email, password=body.password,
            )
        except service.AuthError as exc:
            await db.rollback()
            raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
        await db.commit()
        _set_session(response, user.id)
        return {"ok": True, "user": {"id": user.id, "username": user.username}}

    # (c) normal invite registration — service flags + rate limit apply here ONLY.
    #     TWO-STAGE: consume the invite, create a 'claiming' shell + mint a claim token,
    #     hand it off via the one-time claim cookie, and redirect to the setup page.
    #     username/email in the body are tolerated-but-IGNORED here (kept so the old
    #     frontend contract doesn't break); credentials are set at Stage 2 (/web/claim).
    #     The rate limit lives here (not as a decorator) so admin/bypass commands above
    #     return before any counting and can never be 429-locked out of the console.
    if _invite_rate_limited(ip):
        raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "too many attempts; try again later"})
    if await flags.get_flag(db, "maintenance_mode"):
        raise HTTPException(status_code=503, detail={"code": "maintenance", "message": "service under maintenance"})
    if not await flags.get_flag(db, "registration_enabled"):
        raise HTTPException(status_code=403, detail={"code": "registration_disabled", "message": "registration is currently disabled"})
    try:
        _user, raw = await service.register_invite_claim(db, invite_code=body.invite_code)
    except service.AuthError as exc:
        await db.rollback()
        # SAME generic error as a wrong command / bad invite — no oracle.
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    await db.commit()
    _set_claim_cookie(response, raw)
    return {"ok": True, "redirect": "/web/claim"}


# ── application channel (Stage 1): submit a form, get a claim token, review is manual ──
class ApplicationForm(BaseModel):
    who_are_you: str | None = Field(default=None, max_length=500)
    relationship_to_developer: str | None = Field(default=None, max_length=500)
    how_did_you_hear: str | None = Field(default=None, max_length=500)
    other: str | None = Field(default=None, max_length=500)


@router.post("/web/apply", dependencies=[Depends(enforce_origin)])
@limiter.limit("10/hour")
async def web_apply(request: Request, body: ApplicationForm, response: Response,
                    db: AsyncSession = Depends(get_db)):
    """Application channel: NO invite/box field (can never be a second command surface).
    Creates a 'claiming' user + a pending application + a claim token, then returns a
    response BYTE-IDENTICAL to /web/register path (c) so a network observer cannot tell
    which channel was used."""
    if await flags.get_flag(db, "maintenance_mode"):
        raise HTTPException(status_code=503, detail={"code": "maintenance", "message": "service under maintenance"})
    # intake-off + over-ceiling both return the SAME generic 403 as the invite path's
    # disabled response, so neither the flag nor the ceiling is an observable oracle.
    if not await flags.get_flag(db, "pending_intake_enabled"):
        raise HTTPException(status_code=403, detail={"code": "registration_disabled", "message": "registration is currently disabled"})
    if await service.count_outstanding_applications(db) >= CONFIG.pending_outstanding_max:
        raise HTTPException(status_code=403, detail={"code": "registration_disabled", "message": "registration is currently disabled"})
    try:
        _user, raw = await service.submit_application(
            db,
            who_are_you=body.who_are_you,
            relationship_to_developer=body.relationship_to_developer,
            how_did_you_hear=body.how_did_you_hear,
            other=body.other,
        )
    except service.AuthError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    await db.commit()
    _set_claim_cookie(response, raw)
    return {"ok": True, "redirect": "/web/claim"}


# ── setup / claim page (Stage 2): server-checked; renders ONLY with a live claim cookie ──
@router.get("/web/claim", response_class=HTMLResponse)
async def page_claim(request: Request, db: AsyncSession = Depends(get_db)):
    """Server-checked setup page. Reads the httpOnly claim cookie (JS can't); if it maps
    to a live claim token, render the setup form with a fresh CSRF token; otherwise 303 to
    '/' exactly like the salted admin page — so the claim step 'does not exist' without a
    live claim (no oracle that a claim flow exists)."""
    raw = request.cookies.get(CONFIG.claim_cookie_name)
    row = await tokens.peek_claim_token(db, raw) if raw else None
    if row is None:
        return RedirectResponse("/", status_code=303)
    csrf = secrets.token_urlsafe(24)
    html = HTMLResponse(_SETUP_PAGE.replace("__CSRF__", csrf))
    # double-submit: the same token in an httpOnly strict cookie scoped to /web/claim.
    html.set_cookie(
        CONFIG.claim_csrf_cookie_name, csrf,
        max_age=CONFIG.claim_ttl_minutes * 60,
        httponly=True, secure=CONFIG.cookie_secure, samesite="strict", path="/web/claim",
    )
    return html


class ClaimSetup(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    csrf: str = ""


@router.post("/web/claim", dependencies=[Depends(enforce_origin)])
@limiter.limit("10/hour")
async def web_claim(request: Request, body: ClaimSetup, response: Response,
                    db: AsyncSession = Depends(get_db)):
    """Stage 2 consume + activate. ONE generic error for ANY failure (bad/expired/used
    token, taken username, CSRF fail) so it is neither a stolen-cookie nor a username
    oracle. Recoverable failures (username taken / bad format) do NOT consume the token —
    a rollback undoes the atomic used_at flip — so the user can retry."""
    generic = HTTPException(status_code=400, detail={"code": "claim_invalid", "message": "could not complete setup"})
    raw = request.cookies.get(CONFIG.claim_cookie_name)
    csrf_cookie = request.cookies.get(CONFIG.claim_csrf_cookie_name) or ""

    # CSRF double-submit failure is hostile/terminal. A legit flow ALWAYS carries the
    # matching csrf (GET /web/claim set both), so a present-cookie-but-bad-csrf request is
    # tampering: BURN the token so a captured one-time cookie can't be retried, then clear
    # the cookies. _csrf_ok is bytes-based so a non-ASCII csrf can never 500 (no oracle).
    if not raw or not _csrf_ok(body.csrf, csrf_cookie):
        if raw:
            try:
                await tokens.consume_claim_token(db, raw)  # single-use burn (guarded UPDATE)
                await db.commit()
            except Exception:
                await db.rollback()
        _clear_claim_cookie(response)
        _clear_claim_csrf_cookie(response)
        raise generic

    if not _USERNAME_RE.match(body.username or ""):
        raise generic  # recoverable: token NOT consumed, cookie kept, user can retry

    try:
        user = await service.activate_claim(
            db, raw_token=raw, username=body.username, password=body.password
        )
    except service.AuthError:
        await db.rollback()  # undoes the used_at flip on a uniqueness failure -> retry
        raise generic
    await db.commit()
    _set_session(response, user.id)          # mint the normal session
    _clear_claim_cookie(response)            # spent one-time cookies gone
    _clear_claim_csrf_cookie(response)
    return {"ok": True, "redirect": "/account"}


class WebLogin(BaseModel):
    identifier: str
    password: str


@router.post("/web/login", dependencies=[Depends(enforce_origin)])
@limiter.limit("10/minute")
async def web_login(request: Request, body: WebLogin, response: Response,
                    db: AsyncSession = Depends(get_db)):
    if await flags.get_flag(db, "maintenance_mode"):
        raise HTTPException(status_code=503, detail={"code": "maintenance", "message": "service under maintenance"})
    if not await flags.get_flag(db, "login_enabled"):
        raise HTTPException(status_code=403, detail={"code": "login_disabled", "message": "login is currently disabled"})
    try:
        user = await service.authenticate(db, body.identifier, body.password)
    except service.AuthError as exc:
        await db.commit()
        raise HTTPException(status_code=401, detail={"code": exc.code, "message": str(exc)})
    await db.commit()
    _set_session(response, user.id)
    return {"ok": True, "user": {"id": user.id, "username": user.username}}


@router.post("/web/logout")
async def web_logout(response: Response):
    _clear_session(response)
    return {"ok": True}


@router.get("/web/session")
async def web_session(user: User = Depends(get_web_user)):
    return {
        "id": user.id, "username": user.username, "email": user.email,
        "role": user.role, "status": user.status,  # 'active' | 'pending_review' (for the review banner)
        "email_verified": user.email_verified_at is not None,
    }


# ── account center (the user's own account page) ─────────────────────────────
@router.get("/web/account")
async def web_account(db: AsyncSession = Depends(get_db), user: User = Depends(get_web_user)):
    """Everything the account page needs about the logged-in user: profile + quota + usage."""
    quota = await billing.quota_status(db, user.id)
    usage = await billing.usage_stats(db, user.id)
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "status": user.status,
        "role": user.role,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "quota": quota,   # {balance, daily_limit, daily_used, unit}
        "usage": usage,   # {api_calls, tokens_used, unit}
    }


class RenameReq(BaseModel):
    username: str = Field(min_length=3, max_length=64)


@router.post("/web/account/username", dependencies=[Depends(enforce_origin)])
async def web_rename(body: RenameReq, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_web_user)):
    """Let a user change their own username. Uniqueness enforced by the DB constraint;
    a collision returns a specific 409 (this is the user's OWN account — not an
    unauthenticated enumeration surface — so a clear message is appropriate)."""
    if not _USERNAME_RE.match(body.username):
        raise HTTPException(status_code=400, detail={"code": "invalid_username",
                            "message": "username must be 3-64 chars of A-Za-z0-9_.-"})
    try:
        user.username = body.username
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "username_taken",
                            "message": "that username is already taken"})
    db.add(AuditLog(user_id=user.id, event="account.rename"))
    await db.commit()
    return {"ok": True, "username": user.username}


class WebAuthorize(BaseModel):
    code_challenge: str
    code_challenge_method: str = "S256"
    redirect_uri: str | None = None
    scope: str | None = None
    state: str | None = None


@router.post("/web/authorize", dependencies=[Depends(enforce_origin)])
async def web_authorize(body: WebAuthorize, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_web_user)):
    """Consent action: the logged-in browser mints a one-time PKCE code for the client."""
    code = await tokens.issue_auth_code(
        db, user.id, body.code_challenge, method=body.code_challenge_method,
        redirect_uri=body.redirect_uri, scope=body.scope,
    )
    await db.commit()
    return {"code": code, "redirect_uri": body.redirect_uri, "state": body.state}
