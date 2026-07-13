"""Server-returned static HTML shells for the website.

Deliberately static: no server-side templating of user data (avoids injection).
All dynamic data is fetched by JS from /web/* and written with textContent
(never innerHTML), so a username can't become an XSS payload.

Visual design: owner-approved Claude-Design mockups (dark #17181B / amber
#E3A455, Space Grotesk + Noto Sans SC + JetBrains Mono). Google Fonts are
linked with a full system-font fallback stack so the pages render correctly
even when the font CDN is unreachable. No external JS.
"""

# ── legacy base style: kept ONLY for AUTHORIZE_PAGE (no redesign supplied) ────
_STYLE = """
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
    background:#0f0f0f; color:#e8e8e8; display:flex; min-height:100vh; align-items:center; justify-content:center; }
  .card { width:100%; max-width:360px; background:#1a1a1a; border:1px solid #2a2a2a;
    border-radius:12px; padding:28px 24px; }
  h1 { font-size:18px; margin:0 0 4px; }
  .sub { color:#8a8a8a; font-size:13px; margin:0 0 20px; }
  label { display:block; font-size:12px; color:#a8a8a8; margin:12px 0 4px; }
  input { width:100%; padding:9px 11px; background:#111; border:1px solid #2f2f2f; border-radius:8px;
    color:#eee; font-size:14px; outline:none; }
  input:focus { border-color:#3a6; }
  button { width:100%; margin-top:18px; padding:10px; border:0; border-radius:8px; cursor:pointer;
    background:#2f9e6f; color:#04140d; font-weight:600; font-size:14px; }
  button.ghost { background:transparent; border:1px solid #333; color:#ccc; margin-top:8px; }
  .msg { font-size:13px; margin-top:12px; min-height:18px; }
  .err { color:#e57373; } .ok { color:#7fd6a3; }
  .row { display:flex; gap:8px; align-items:center; }
  .muted { color:#8a8a8a; font-size:12px; }
  a { color:#7fd6a3; cursor:pointer; }
</style>
"""

AUTHORIZE_PAGE = _STYLE + """
<div class="card">
  <h1>授权登录</h1>
  <p class="sub" id="who">正在检查登录状态…</p>
  <div id="consent" style="display:none">
    <p class="muted">Vonish 桌面客户端请求以你的身份登录。</p>
    <button onclick="approve()">同意授权</button>
    <button class="ghost" onclick="location.href='/account'">取消</button>
  </div>
  <div class="msg" id="msg"></div>
</div>
<script>
  const qs = new URLSearchParams(location.search);
  const challenge = qs.get('code_challenge');
  const method = qs.get('code_challenge_method') || 'S256';
  const redirect = qs.get('redirect_uri');
  const state = qs.get('state');
  const msg = document.getElementById('msg');
  function fail(t){ msg.className='msg err'; msg.textContent=t; }
  (async () => {
    if(!challenge){ fail('缺少 code_challenge 参数。'); return; }
    const s = await fetch('/web/session');
    if(s.status === 401){ location.href = '/?next=' + encodeURIComponent(location.pathname + location.search); return; }
    const u = await s.json();
    document.getElementById('who').textContent = '以 ' + (u.username || u.id) + ' 的身份授权';
    document.getElementById('consent').style.display = 'block';
  })();
  async function approve(){
    try{
      const r = await fetch('/web/authorize', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({code_challenge:challenge, code_challenge_method:method, redirect_uri:redirect, state:state})});
      if(!r.ok) throw ('HTTP ' + r.status);
      const d = await r.json();
      if(redirect){
        const sep = redirect.includes('?') ? '&' : '?';
        const url = redirect + sep + 'code=' + encodeURIComponent(d.code) + (state?('&state='+encodeURIComponent(state)):'');
        msg.className='msg ok'; msg.textContent = '已授权，正在唤起客户端…请回到 App 继续。';
        location.href = url;   // deep link (e.g. vonish://cb) back to the desktop client
      } else {
        msg.className='msg ok'; msg.textContent = '授权码：' + d.code + '（请回到客户端粘贴）';
      }
    }catch(e){ fail(String(e)); }
  }
</script>
"""

# ── shared design-system head (fonts + base css), per the approved mockups ────
_FONT_LINKS = """<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Noto+Sans+SC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">"""

_BASE_CSS = """
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#17181B;color:#EAE5DA;
  font-family:'Space Grotesk','Noto Sans SC','PingFang SC',-apple-system,'Microsoft YaHei',sans-serif}
.mono{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace}
input,textarea,button,select{font-family:inherit}
input::placeholder,textarea::placeholder{color:inherit;opacity:.35}
a{color:#E3A455;text-decoration:none}
.inp{width:100%;height:44px;padding:0 14px;background:rgba(235,230,220,0.05);
  border:1px solid rgba(235,230,220,0.1);border-radius:10px;color:#EAE5DA;font-size:13.5px;outline:none}
.inp:focus{border-color:rgba(227,164,85,0.65);box-shadow:0 0 0 3px rgba(227,164,85,0.14)}
textarea.inp{height:auto;padding:11px 14px;font-size:13px;resize:none;line-height:1.5}
.lbl{font-size:12px;letter-spacing:.5px;color:#8B8578}
.btn{height:46px;border:none;border-radius:10px;background:#E3A455;color:#241708;
  font-size:14px;font-weight:600;letter-spacing:.5px;cursor:pointer;width:100%}
.btn:hover{background:#F0B96B}
.btn:active{transform:scale(.99)}
.btn:disabled{opacity:.55;cursor:default}
.ferr{font-size:11.5px;color:#FF6B7D;min-height:0}
@media (prefers-reduced-motion:reduce){*{animation:none !important}}
@keyframes vnSpin{to{transform:rotate(360deg)}}
@keyframes vnBlink{0%,48%{opacity:1}52%,100%{opacity:0}}
@keyframes vnPulse{0%,100%{opacity:.25}50%{opacity:1}}
@keyframes vnDrift{0%{background-position:0 0}100%{background-position:120px -120px}}
@keyframes vnBreathe{0%,100%{transform:scale(1);opacity:.65}50%{transform:scale(1.06);opacity:1}}
"""

# ── login / register page (GET /) ─────────────────────────
LOGIN_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vonish · 登录</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Noto+Sans+SC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#17181B;color:#EAE5DA;
  font-family:'Space Grotesk','Noto Sans SC','PingFang SC',-apple-system,'Microsoft YaHei',sans-serif}
.mono{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace}
input,textarea,button,select{font-family:inherit}
input::placeholder,textarea::placeholder{color:inherit;opacity:.35}
a{color:#E3A455;text-decoration:none}
.inp{width:100%;height:44px;padding:0 14px;background:rgba(235,230,220,0.05);
  border:1px solid rgba(235,230,220,0.1);border-radius:10px;color:#EAE5DA;font-size:13.5px;outline:none}
.inp:focus{border-color:rgba(227,164,85,0.65);box-shadow:0 0 0 3px rgba(227,164,85,0.14)}
textarea.inp{height:auto;padding:11px 14px;font-size:13px;resize:none;line-height:1.5}
.lbl{font-size:12px;letter-spacing:.5px;color:#8B8578}
.btn{height:46px;border:none;border-radius:10px;background:#E3A455;color:#241708;
  font-size:14px;font-weight:600;letter-spacing:.5px;cursor:pointer;width:100%}
.btn:hover{background:#F0B96B}
.btn:active{transform:scale(.99)}
.btn:disabled{opacity:.55;cursor:default}
.ferr{font-size:11.5px;color:#FF6B7D;min-height:0}
@media (prefers-reduced-motion:reduce){*{animation:none !important}}
@keyframes vnSpin{to{transform:rotate(360deg)}}
@keyframes vnBlink{0%,48%{opacity:1}52%,100%{opacity:0}}
@keyframes vnPulse{0%,100%{opacity:.25}50%{opacity:1}}
@keyframes vnDrift{0%{background-position:0 0}100%{background-position:120px -120px}}
@keyframes vnBreathe{0%,100%{transform:scale(1);opacity:.65}50%{transform:scale(1.06);opacity:1}}
@keyframes vnPC{0%,16%{opacity:0}18%{opacity:1}93%{opacity:1}97%,100%{opacity:0}}
@keyframes vnS1{0%,20%{opacity:0}21%,24%{opacity:1}25%,100%{opacity:0}}
@keyframes vnS2{0%,26%{opacity:0}27%,30%{opacity:1}31%,100%{opacity:0}}
@keyframes vnS3{0%,32%{opacity:0}33%,36%{opacity:1}37%,100%{opacity:0}}
@keyframes vnS4{0%,38%{opacity:0}39%,42%{opacity:1}43%,100%{opacity:0}}
@keyframes vnS5{0%,44%{opacity:0}45%,48%{opacity:1}49%,100%{opacity:0}}
@keyframes vnC1{0%,25%{opacity:0}27%{opacity:1}93%{opacity:1}97%,100%{opacity:0}}
@keyframes vnC2{0%,31%{opacity:0}33%{opacity:1}93%{opacity:1}97%,100%{opacity:0}}
@keyframes vnC3{0%,37%{opacity:0}39%{opacity:1}93%{opacity:1}97%,100%{opacity:0}}
@keyframes vnC4{0%,43%{opacity:0}45%{opacity:1}93%{opacity:1}97%,100%{opacity:0}}
@keyframes vnC5{0%,49%{opacity:0}51%{opacity:1}93%{opacity:1}97%,100%{opacity:0}}
@keyframes vnGL{0%,58%{opacity:0}60%{opacity:1}93%{opacity:1}97%,100%{opacity:0}}
@keyframes vnGW{0%,60%{opacity:0}68%{opacity:.9}88%{opacity:.5}96%,100%{opacity:0}}
@keyframes vnRing{0%{transform:scale(.14);opacity:0}10%{opacity:.5}100%{transform:scale(1);opacity:0}}
@keyframes vnWire{to{stroke-dashoffset:-56}}
.wrap{width:100vw;height:100vh;min-height:640px;display:grid;grid-template-columns:440px 1fr;
  position:relative;overflow:hidden}
.panel{position:relative;background:#101113;border-right:1px solid rgba(235,230,220,0.08);
  padding:40px 48px 32px;display:flex;flex-direction:column;z-index:3;overflow:auto}
.logo{display:flex;align-items:center;gap:10px;flex:none}
.gem{width:10px;height:10px;background:#E3A455;transform:rotate(45deg);border-radius:2px}
.h1{font-size:24px;font-weight:600}
.sub{margin-top:9px;font-size:13px;color:#8B8578}
.tabs{display:flex;gap:22px;margin-top:28px;border-bottom:1px solid rgba(235,230,220,0.09)}
.tab{padding-bottom:10px;font-size:13.5px;color:#6E6960;cursor:pointer;
  border-bottom:2px solid transparent;margin-bottom:-1px}
.tab:hover{color:#B9B3A6}
.tab.on{color:#EAE5DA;font-weight:600;border-bottom-color:#E3A455;cursor:default}
.seg{display:flex;background:rgba(235,230,220,0.06);border-radius:10px;padding:3px;margin-top:22px}
.seg div{flex:1;text-align:center;padding:8px 0;font-size:12.5px;color:#8B8578;cursor:pointer;border-radius:8px}
.seg div:hover{color:#EAE5DA}
.seg div.on{color:#EAE5DA;font-weight:600;background:rgba(235,230,220,0.12);cursor:default}
.foot{border-top:1px solid rgba(235,230,220,0.08);padding-top:14px;display:flex;
  justify-content:space-between;font-size:10px;color:#6E6960;flex:none}
.field{position:relative;overflow:hidden;cursor:grab;user-select:none;touch-action:none}
.vcard{position:absolute;background:rgba(16,17,19,0.92);border:1px solid rgba(235,230,220,0.14);
  border-radius:10px;box-shadow:0 14px 30px rgba(0,0,0,0.4);transition:transform .25s,border-color .25s,box-shadow .25s}
.vcard:hover{transform:translateY(-3px);border-color:rgba(227,164,85,0.55);box-shadow:0 22px 44px rgba(0,0,0,0.55)}
.pin{position:absolute;width:10px;height:10px;border-radius:50%;background:#17181B;box-sizing:border-box}
@media (max-width:960px){
  .wrap{grid-template-columns:1fr;height:auto;min-height:100vh}
  .field{display:none}
  .panel{border-right:none;min-height:100vh}
}
</style>
</head>
<body>
<div class="wrap">
  <aside class="panel">
    <div class="logo">
      <span class="gem"></span>
      <span style="font-size:15px;font-weight:600;letter-spacing:.3px">Vonish</span>
      <span class="mono" style="font-size:11.5px;color:#6E6960;letter-spacing:1px">agent</span>
    </div>

    <!-- 登录 -->
    <div id="v_login">
      <div style="margin-top:44px">
        <div class="h1">欢迎回来</div>
        <div class="sub">登录以继续你的工作台</div>
      </div>
      <div class="tabs">
        <div class="tab on">登录</div>
        <div class="tab" onclick="showView('reg')">注册</div>
      </div>
      <div style="margin-top:24px;display:flex;flex-direction:column;gap:16px">
        <div>
          <div class="lbl">用户名 / 邮箱</div>
          <input id="li_id" class="inp" style="margin-top:8px" placeholder="你的用户名" autocomplete="username">
        </div>
        <div>
          <div style="display:flex;justify-content:space-between;align-items:baseline">
            <div class="lbl">密码</div>
            <a href="#" style="font-size:11px;color:#6E6960">忘记密码?</a>
          </div>
          <input id="li_pw" class="inp" style="margin-top:8px" type="password" placeholder="&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;&#8226;" autocomplete="current-password">
        </div>
        <div class="ferr" id="e_login"></div>
        <button class="btn" id="b_login" style="margin-top:4px" onclick="doLogin()">进入工作台</button>
      </div>
    </div>

    <!-- 注册 -->
    <div id="v_reg" style="display:none">
      <div style="margin-top:44px">
        <div class="h1">创建账户</div>
        <div class="sub" id="regSub">第 1 步 · 验证邀请码，再设定你的账号</div>
      </div>
      <div class="tabs">
        <div class="tab" onclick="showView('login')">登录</div>
        <div class="tab on">注册</div>
      </div>
      <div class="seg">
        <div id="sg_inv" class="on" onclick="showMode('invite')">邀请码注册</div>
        <div id="sg_app" onclick="showMode('apply')">申请注册</div>
      </div>

      <div id="m_invite" style="margin-top:22px">
        <div class="lbl">邀请码</div>
        <input id="rg_inv" class="inp mono" style="margin-top:8px;color:#E3A455;font-size:13px;letter-spacing:1px" placeholder="粘贴你的邀请码" autocomplete="off">
        <div style="margin-top:14px">
          <div class="lbl">密码</div>
          <input id="rg_pw" class="inp" style="margin-top:8px" type="password" placeholder="至少 8 位" autocomplete="new-password">
        </div>
        <div class="ferr" id="e_inv" style="margin-top:8px"></div>
        <div style="margin-top:10px;font-size:11.5px;color:#6E6960;line-height:1.6">验证通过后进入下一步，设定用户名与登录密码。</div>
        <button class="btn" id="b_inv" style="margin-top:18px" onclick="doInvite()">验证并继续</button>
      </div>

      <div id="m_apply" style="display:none;margin-top:20px">
        <div style="display:flex;flex-direction:column;gap:13px">
          <div>
            <div class="lbl">你是谁</div>
            <input id="ap_who" class="inp" style="margin-top:7px;height:42px" maxlength="500" placeholder="名字 / 昵称 / 职业">
          </div>
          <div>
            <div class="lbl">你和开发者的关系</div>
            <input id="ap_rel" class="inp" style="margin-top:7px;height:42px" maxlength="500" placeholder="同事 / 网友 / 未曾相识">
          </div>
          <div>
            <div class="lbl">你从哪了解到这个项目</div>
            <input id="ap_how" class="inp" style="margin-top:7px;height:42px" maxlength="500" placeholder="朋友推荐 / 社区 / 其他">
          </div>
          <div>
            <div class="lbl">其他想说的 <span style="color:#6E6960">(可选)</span></div>
            <textarea id="ap_other" class="inp" style="margin-top:7px" rows="2" maxlength="500" placeholder="想让开发者知道的任何事"></textarea>
          </div>
          <div class="ferr" id="e_app"></div>
          <button class="btn" id="b_app" style="height:45px" onclick="doApply()">提交申请</button>
          <div style="font-size:11.5px;color:#6E6960;line-height:1.6">提交后即可先行设定账号；审核通过前部分功能受限。</div>
        </div>
      </div>
    </div>

    <div style="flex:1;min-height:24px"></div>
    <div class="foot mono">
      <span>account.vonish.dev · 已加密</span>
      <span style="display:flex;align-items:center;gap:6px"><span style="width:5px;height:5px;border-radius:50%;background:#E3A455"></span>会话受保护</span>
    </div>
  </aside>

  <section class="field" id="field">
    <div id="pan" style="position:absolute;inset:0;will-change:transform">
      <div style="position:absolute;inset:-1400px;background:repeating-linear-gradient(0deg,rgba(235,230,220,0.045) 0 1px,transparent 1px 24px),repeating-linear-gradient(90deg,rgba(235,230,220,0.045) 0 1px,transparent 1px 24px),repeating-linear-gradient(0deg,rgba(235,230,220,0.07) 0 1px,transparent 1px 120px),repeating-linear-gradient(90deg,rgba(235,230,220,0.07) 0 1px,transparent 1px 120px);animation:vnDrift 7.5s linear infinite"></div>
      <div style="position:absolute;left:-260px;top:-380px;width:1150px;height:900px;border-radius:50%;background:radial-gradient(closest-side,rgba(227,164,85,0.075),transparent 72%);animation:vnBreathe 5s ease-in-out infinite"></div>

      <div style="position:absolute;left:50%;top:50%;width:1000px;height:900px;margin-left:-500px;margin-top:-450px">
        <div style="position:absolute;left:965px;top:390px;width:0;height:0">
          <div style="position:absolute;left:-320px;top:-320px;width:640px;height:640px;border:1px solid rgba(227,164,85,0.45);border-radius:50%;opacity:0;transform:scale(.14);animation:vnRing 15s linear infinite"></div>
          <div style="position:absolute;left:-320px;top:-320px;width:640px;height:640px;border:1px solid rgba(227,164,85,0.45);border-radius:50%;opacity:0;transform:scale(.14);animation:vnRing 15s linear infinite;animation-delay:-5s"></div>
          <div style="position:absolute;left:-320px;top:-320px;width:640px;height:640px;border:1px solid rgba(235,230,220,0.3);border-radius:50%;opacity:0;transform:scale(.14);animation:vnRing 15s linear infinite;animation-delay:-10s"></div>
        </div>

        <svg width="1000" height="900" viewBox="0 0 1000 900" style="position:absolute;inset:0;pointer-events:none">
          <path d="M275 336 C305 336 300 316 330 316" fill="none" stroke="rgba(235,230,220,0.3)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M505 366 C550 366 530 168 575 168" fill="none" stroke="rgba(235,230,220,0.22)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M505 390 C550 390 530 273 575 273" fill="none" stroke="rgba(235,230,220,0.22)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M505 414 C550 414 530 378 575 378" fill="none" stroke="rgba(235,230,220,0.22)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M505 438 C550 438 530 483 575 483" fill="none" stroke="rgba(235,230,220,0.22)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M505 462 C550 462 530 588 575 588" fill="none" stroke="rgba(235,230,220,0.22)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M750 168 C795 168 755 390 800 390" fill="none" stroke="rgba(227,164,85,0.38)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M750 273 C795 273 755 390 800 390" fill="none" stroke="rgba(227,164,85,0.38)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M750 378 C795 378 755 390 800 390" fill="none" stroke="rgba(227,164,85,0.38)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M750 483 C795 483 755 390 800 390" fill="none" stroke="rgba(227,164,85,0.38)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
          <path d="M750 588 C795 588 755 390 800 390" fill="none" stroke="rgba(227,164,85,0.38)" stroke-width="1.5" stroke-dasharray="7 7" style="animation:vnWire 1.5s linear infinite"></path>
        </svg>

        <div class="vcard" style="left:40px;top:320px;width:235px">
          <div style="padding:8px 12px;border-bottom:1px solid rgba(235,230,220,0.08);display:flex;align-items:center;gap:8px;background:rgba(227,164,85,0.07);border-radius:10px 10px 0 0">
            <span style="width:7px;height:7px;background:#E3A455;transform:rotate(45deg);flex:none"></span>
            <span class="mono" style="font-size:10px;letter-spacing:1.5px;color:#B9B3A6">事件 · 你 &#10095;</span>
          </div>
          <div style="padding:11px 12px;font-size:12px;line-height:1.6;color:#EAE5DA">帮我研究 2026 AI Agent 趋势，做一份 PPT。<span style="display:inline-block;width:6px;height:12px;background:#E3A455;vertical-align:-2px;animation:vnBlink .75s steps(1) infinite"></span></div>
          <span class="pin" style="right:-5px;top:11px;border:1.5px solid rgba(227,164,85,0.7)"></span>
        </div>

        <div class="vcard" style="left:330px;top:300px;width:175px">
          <div style="padding:8px 12px;border-bottom:1px solid rgba(235,230,220,0.08);display:flex;align-items:center;gap:8px;background:rgba(235,230,220,0.04);border-radius:10px 10px 0 0">
            <span style="width:7px;height:7px;border:1.5px solid rgba(235,230,220,0.5);flex:none;box-sizing:border-box"></span>
            <span class="mono" style="font-size:10px;letter-spacing:1.5px;color:#B9B3A6">vonish · 拆解</span>
          </div>
          <div style="padding:8px 12px 10px">
            <div style="font-size:11px;color:#B9B3A6">已拆解<span style="animation:vnPC 15s linear infinite"> · 5 步</span></div>
            <div style="margin-top:6px;display:flex;flex-direction:column">
              <div class="mono" style="height:24px;display:flex;align-items:center;justify-content:flex-end;font-size:9.5px;color:#6E6960">01 检索 &#9679;</div>
              <div class="mono" style="height:24px;display:flex;align-items:center;justify-content:flex-end;font-size:9.5px;color:#6E6960">02 读料 &#9679;</div>
              <div class="mono" style="height:24px;display:flex;align-items:center;justify-content:flex-end;font-size:9.5px;color:#6E6960">03 浏览 &#9679;</div>
              <div class="mono" style="height:24px;display:flex;align-items:center;justify-content:flex-end;font-size:9.5px;color:#6E6960">04 归纳 &#9679;</div>
              <div class="mono" style="height:24px;display:flex;align-items:center;justify-content:flex-end;font-size:9.5px;color:#6E6960">05 排版 &#9679;</div>
            </div>
          </div>
          <span class="pin" style="left:-5px;top:11px;border:1.5px solid rgba(235,230,220,0.45)"></span>
        </div>

        <div class="vcard" style="left:575px;top:140px;width:175px;border-radius:9px;padding:9px 12px 10px">
          <div style="display:flex;align-items:center;gap:9px">
            <span style="position:relative;width:13px;height:11px;display:inline-block;flex:none"><span style="position:absolute;left:1px;top:1px;width:7px;height:7px;border:1.5px solid rgba(227,164,85,0.9);border-top-color:transparent;border-radius:50%;opacity:0;animation:vnSpin 1.25s linear infinite,vnS1 15s linear infinite"></span><span style="position:absolute;left:0;top:-1px;color:#E3A455;font-size:11px;animation:vnC1 15s linear infinite">&#10003;</span></span>
            <span class="mono" style="font-size:11.5px;color:#EAE5DA">web_search</span>
          </div>
          <div style="margin-top:5px;font-size:10px;color:#6E6960">检索公开来源</div>
          <span class="pin" style="left:-5px;top:22px;border:1.5px solid rgba(235,230,220,0.45)"></span>
          <span class="pin" style="right:-5px;top:22px;border:1.5px solid rgba(227,164,85,0.6)"></span>
        </div>
        <div class="vcard" style="left:575px;top:245px;width:175px;border-radius:9px;padding:9px 12px 10px">
          <div style="display:flex;align-items:center;gap:9px">
            <span style="position:relative;width:13px;height:11px;display:inline-block;flex:none"><span style="position:absolute;left:1px;top:1px;width:7px;height:7px;border:1.5px solid rgba(227,164,85,0.9);border-top-color:transparent;border-radius:50%;opacity:0;animation:vnSpin 1.25s linear infinite,vnS2 15s linear infinite"></span><span style="position:absolute;left:0;top:-1px;color:#E3A455;font-size:11px;animation:vnC2 15s linear infinite">&#10003;</span></span>
            <span class="mono" style="font-size:11.5px;color:#EAE5DA">read_file</span>
          </div>
          <div style="margin-top:5px;font-size:10px;color:#6E6960">读取你给的资料</div>
          <span class="pin" style="left:-5px;top:22px;border:1.5px solid rgba(235,230,220,0.45)"></span>
          <span class="pin" style="right:-5px;top:22px;border:1.5px solid rgba(227,164,85,0.6)"></span>
        </div>
        <div class="vcard" style="left:575px;top:350px;width:175px;border-radius:9px;padding:9px 12px 10px">
          <div style="display:flex;align-items:center;gap:9px">
            <span style="position:relative;width:13px;height:11px;display:inline-block;flex:none"><span style="position:absolute;left:1px;top:1px;width:7px;height:7px;border:1.5px solid rgba(227,164,85,0.9);border-top-color:transparent;border-radius:50%;opacity:0;animation:vnSpin 1.25s linear infinite,vnS3 15s linear infinite"></span><span style="position:absolute;left:0;top:-1px;color:#E3A455;font-size:11px;animation:vnC3 15s linear infinite">&#10003;</span></span>
            <span class="mono" style="font-size:11.5px;color:#EAE5DA">browse</span>
          </div>
          <div style="margin-top:5px;font-size:10px;color:#6E6960">深入页面核对</div>
          <span class="pin" style="left:-5px;top:22px;border:1.5px solid rgba(235,230,220,0.45)"></span>
          <span class="pin" style="right:-5px;top:22px;border:1.5px solid rgba(227,164,85,0.6)"></span>
        </div>
        <div class="vcard" style="left:575px;top:455px;width:175px;border-radius:9px;padding:9px 12px 10px">
          <div style="display:flex;align-items:center;gap:9px">
            <span style="position:relative;width:13px;height:11px;display:inline-block;flex:none"><span style="position:absolute;left:1px;top:1px;width:7px;height:7px;border:1.5px solid rgba(227,164,85,0.9);border-top-color:transparent;border-radius:50%;opacity:0;animation:vnSpin 1.25s linear infinite,vnS4 15s linear infinite"></span><span style="position:absolute;left:0;top:-1px;color:#E3A455;font-size:11px;animation:vnC4 15s linear infinite">&#10003;</span></span>
            <span class="mono" style="font-size:11.5px;color:#EAE5DA">summarize</span>
          </div>
          <div style="margin-top:5px;font-size:10px;color:#6E6960">归纳核心要点</div>
          <span class="pin" style="left:-5px;top:22px;border:1.5px solid rgba(235,230,220,0.45)"></span>
          <span class="pin" style="right:-5px;top:22px;border:1.5px solid rgba(227,164,85,0.6)"></span>
        </div>
        <div class="vcard" style="left:575px;top:560px;width:175px;border-radius:9px;padding:9px 12px 10px">
          <div style="display:flex;align-items:center;gap:9px">
            <span style="position:relative;width:13px;height:11px;display:inline-block;flex:none"><span style="position:absolute;left:1px;top:1px;width:7px;height:7px;border:1.5px solid rgba(227,164,85,0.9);border-top-color:transparent;border-radius:50%;opacity:0;animation:vnSpin 1.25s linear infinite,vnS5 15s linear infinite"></span><span style="position:absolute;left:0;top:-1px;color:#E3A455;font-size:11px;animation:vnC5 15s linear infinite">&#10003;</span></span>
            <span class="mono" style="font-size:11.5px;color:#EAE5DA">ppt.create</span>
          </div>
          <div style="margin-top:5px;font-size:10px;color:#6E6960">排出 12 页幻灯片</div>
          <span class="pin" style="left:-5px;top:22px;border:1.5px solid rgba(235,230,220,0.45)"></span>
          <span class="pin" style="right:-5px;top:22px;border:1.5px solid rgba(227,164,85,0.6)"></span>
        </div>

        <div class="vcard" style="left:800px;top:330px;width:165px;background:rgba(22,19,14,0.95);border-color:rgba(227,164,85,0.5);box-shadow:0 16px 36px rgba(0,0,0,0.5)">
          <div style="position:absolute;inset:0;border-radius:10px;background:radial-gradient(120px 90px at 50% 60%,rgba(227,164,85,0.14),transparent);opacity:0;animation:vnGW 15s linear infinite;pointer-events:none"></div>
          <div style="padding:8px 12px;border-bottom:1px solid rgba(227,164,85,0.2);display:flex;align-items:center;gap:8px">
            <span style="width:7px;height:7px;background:#E3A455;transform:rotate(45deg);flex:none"></span>
            <span class="mono" style="font-size:10px;letter-spacing:1.5px;color:#E3A455">交付 · deliver</span>
          </div>
          <div style="padding:10px 12px 12px">
            <div style="display:flex;align-items:flex-end;gap:4px;height:30px;padding:0 2px">
              <div style="width:7px;height:40%;background:rgba(227,164,85,0.45);border-radius:1.5px"></div>
              <div style="width:7px;height:70%;background:rgba(227,164,85,0.65);border-radius:1.5px"></div>
              <div style="width:7px;height:100%;background:#E3A455;border-radius:1.5px"></div>
              <div style="width:7px;height:55%;background:rgba(227,164,85,0.5);border-radius:1.5px"></div>
            </div>
            <div class="mono" style="margin-top:8px;font-size:10.5px;color:#EAE5DA;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">2026 AI Agent 趋势.pptx</div>
            <div style="margin-top:4px;font-size:10.5px;color:#E3A455;animation:vnGL 15s linear infinite">&#10003; 已交付 · 12 页</div>
          </div>
          <span class="pin" style="left:-5px;top:56px;border:1.5px solid rgba(227,164,85,0.7)"></span>
          <span class="pin" style="right:-5px;top:56px;background:#E3A455;box-shadow:0 0 14px rgba(227,164,85,0.8)"></span>
        </div>
      </div>
    </div>

    <div class="mono" style="position:absolute;top:34px;left:44px;right:44px;display:flex;justify-content:space-between;font-size:10.5px;letter-spacing:2px;color:#6E6960;pointer-events:none">
      <span>OBSERVATION · 按住画布拖动 · 双击回中</span>
      <span style="display:flex;align-items:center;gap:7px"><span style="width:5px;height:5px;border-radius:50%;background:#E3A455;animation:vnPulse 3s ease-in-out infinite"></span>LIVE</span>
    </div>
    <div class="mono" style="position:absolute;left:44px;bottom:30px;font-size:10px;color:rgba(235,230,220,0.35);letter-spacing:1px;pointer-events:none">蓝图观察区 · 连线常流 · 涟漪自交付引脚荡开 · 15s 无缝循环</div>
  </section>
</div>

<script>
  var qsp = new URLSearchParams(location.search);
  var next = qsp.get('next');
  var MSG = {
    invite_invalid: '邀请码无效或已用尽',
    registration_disabled: '当前未开放注册',
    rate_limited: '尝试次数过多，请稍后再试',
    maintenance: '服务维护中，请稍后再试',
    invalid_credentials: '用户名或密码不正确',
    locked: '尝试过于频繁，请稍后再试',
    account_disabled: '该账号已被停用',
    login_disabled: '当前未开放登录',
    csrf: '请求校验未通过，请刷新页面重试'
  };
  function el(id){ return document.getElementById(id); }
  function setErr(id, t){ el(id).textContent = t || ''; }
  function showView(v){
    el('v_login').style.display = v === 'login' ? 'block' : 'none';
    el('v_reg').style.display = v === 'reg' ? 'block' : 'none';
    setErr('e_login'); setErr('e_inv'); setErr('e_app');
  }
  function showMode(m){
    el('m_invite').style.display = m === 'invite' ? 'block' : 'none';
    el('m_apply').style.display = m === 'apply' ? 'block' : 'none';
    el('sg_inv').className = m === 'invite' ? 'on' : '';
    el('sg_app').className = m === 'apply' ? 'on' : '';
    el('regSub').textContent = m === 'invite'
      ? '第 1 步 · 验证邀请码，再设定你的账号'
      : '第 1 步 · 提交申请，先行设定账号';
    setErr('e_inv'); setErr('e_app');
  }
  async function post(url, body){
    var r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(body)});
    if(!r.ok){
      var d = null; try{ d = await r.json(); }catch(e){}
      var code = d && d.detail && d.detail.code;
      var msg = (code && MSG[code]) || (d && d.detail && d.detail.message) || ('请求失败 (HTTP ' + r.status + ')');
      throw msg;
    }
    return r.json();
  }
  function go(d){
    if(d && d.redirect){ location.href = d.redirect; }
    else { location.href = next || '/account'; }
  }
  async function doLogin(){
    var idv = el('li_id').value.trim(), pw = el('li_pw').value;
    if(!idv || !pw){ setErr('e_login', '请填写用户名与密码'); return; }
    var b = el('b_login'); b.disabled = true; setErr('e_login');
    try{ var d = await post('/web/login', {identifier: idv, password: pw}); go(d); }
    catch(e){ setErr('e_login', String(e)); b.disabled = false; }
  }
  async function doInvite(){
    var inv = el('rg_inv').value.trim(), pw = el('rg_pw').value;
    if(!inv){ setErr('e_inv', '请填写邀请码'); return; }
    if(pw.length < 8){ setErr('e_inv', '密码至少 8 位'); return; }
    var b = el('b_inv'); b.disabled = true; setErr('e_inv');
    try{ var d = await post('/web/register', {invite_code: inv, password: pw}); go(d); }
    catch(e){ setErr('e_inv', String(e)); b.disabled = false; }
  }
  async function doApply(){
    var who = el('ap_who').value.trim();
    if(!who){ setErr('e_app', '「你是谁」是必填的'); return; }
    var b = el('b_app'); b.disabled = true; setErr('e_app');
    try{
      var d = await post('/web/apply', {
        who_are_you: who,
        relationship_to_developer: el('ap_rel').value.trim() || null,
        how_did_you_hear: el('ap_how').value.trim() || null,
        other: el('ap_other').value.trim() || null
      });
      go(d);
    }catch(e){ setErr('e_app', String(e)); b.disabled = false; }
  }
  document.addEventListener('keydown', function(ev){
    if(ev.key !== 'Enter' || ev.target.tagName === 'TEXTAREA') return;
    if(el('v_login').style.display !== 'none'){ doLogin(); }
    else if(el('m_invite').style.display !== 'none'){ doInvite(); }
  });

  // observation canvas: drag to pan, double-click to recenter
  (function(){
    var field = el('field'), pan = el('pan');
    if(!field || !pan) return;
    var x=0, y=0, sx=0, sy=0, ox=0, oy=0, drag=false;
    function cl(v, m){ return Math.max(-m, Math.min(m, v)); }
    field.addEventListener('pointerdown', function(e){
      if(e.button !== 0) return;
      drag = true; sx = e.clientX; sy = e.clientY; ox = x; oy = y;
      field.style.cursor = 'grabbing';
    });
    window.addEventListener('pointermove', function(e){
      if(!drag) return;
      x = cl(ox + (e.clientX - sx), 280);
      y = cl(oy + (e.clientY - sy), 230);
      pan.style.transform = 'translate(' + x + 'px,' + y + 'px)';
    });
    window.addEventListener('pointerup', function(){ drag = false; field.style.cursor = 'grab'; });
    field.addEventListener('dblclick', function(){
      x = 0; y = 0;
      pan.style.transition = 'transform .35s cubic-bezier(.2,.8,.25,1)';
      pan.style.transform = 'translate(0,0)';
      setTimeout(function(){ pan.style.transition = ''; }, 400);
    });
  })();
</script>
</body>
</html>
"""

# ── shared top-nav css for account/admin pages ────────────────────────────────
_NAV_CSS = """
.bgGrid{position:fixed;inset:-140px;background:repeating-linear-gradient(0deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(90deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(0deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px),repeating-linear-gradient(90deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px);animation:vnDrift 7.5s linear infinite;pointer-events:none}
.bgGlow{position:fixed;left:-280px;top:-400px;width:1150px;height:900px;border-radius:50%;background:radial-gradient(closest-side,rgba(227,164,85,0.06),transparent 72%);animation:vnBreathe 5s ease-in-out infinite;pointer-events:none}
.nav{position:relative;z-index:2;height:64px;padding:0 40px;display:flex;align-items:center;gap:28px;background:#101113;border-bottom:1px solid rgba(235,230,220,0.08)}
.nav .logo{display:flex;align-items:center;gap:10px;flex:none}
.gem{width:10px;height:10px;background:#E3A455;transform:rotate(45deg);border-radius:2px}
.navlinks{display:flex;align-items:center;gap:6px;flex:1}
.navlink{padding:6px 14px;border-radius:8px;font-size:13px;color:#4E4A42}
.navlink.on{font-weight:600;background:rgba(227,164,85,0.12);color:#E3A455}
.userpill{display:flex;align-items:center;gap:9px;flex:none;padding:6px 12px;border:1px solid rgba(235,230,220,0.12);border-radius:99px}
.userpill .dot{width:8px;height:8px;background:#E3A455;transform:rotate(45deg);border-radius:1.5px}
.card{position:relative;background:#101113;border:1px solid rgba(235,230,220,0.09);border-radius:14px}
.klabel{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:10.5px;letter-spacing:2px;color:#6E6960}
.pageFoot{margin-top:30px;display:flex;justify-content:space-between;font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:10px;color:#4E4A42;letter-spacing:.5px}
"""

# ── account center (GET /account) ─────────────────────────
ACCOUNT_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>账号 · Vonish</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Noto+Sans+SC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#17181B;color:#EAE5DA;
  font-family:'Space Grotesk','Noto Sans SC','PingFang SC',-apple-system,'Microsoft YaHei',sans-serif}
.mono{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace}
input,textarea,button,select{font-family:inherit}
input::placeholder,textarea::placeholder{color:inherit;opacity:.35}
a{color:#E3A455;text-decoration:none}
.inp{width:100%;height:44px;padding:0 14px;background:rgba(235,230,220,0.05);
  border:1px solid rgba(235,230,220,0.1);border-radius:10px;color:#EAE5DA;font-size:13.5px;outline:none}
.inp:focus{border-color:rgba(227,164,85,0.65);box-shadow:0 0 0 3px rgba(227,164,85,0.14)}
.lbl{font-size:12px;letter-spacing:.5px;color:#8B8578}
.ferr{font-size:11.5px;color:#FF6B7D;min-height:0}
@media (prefers-reduced-motion:reduce){*{animation:none !important}}
@keyframes vnPulse{0%,100%{opacity:.25}50%{opacity:1}}
@keyframes vnDrift{0%{background-position:0 0}100%{background-position:120px -120px}}
@keyframes vnBreathe{0%,100%{transform:scale(1);opacity:.65}50%{transform:scale(1.06);opacity:1}}

.bgGrid{position:fixed;inset:-140px;background:repeating-linear-gradient(0deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(90deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(0deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px),repeating-linear-gradient(90deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px);animation:vnDrift 7.5s linear infinite;pointer-events:none}
.bgGlow{position:fixed;left:-280px;top:-400px;width:1150px;height:900px;border-radius:50%;background:radial-gradient(closest-side,rgba(227,164,85,0.06),transparent 72%);animation:vnBreathe 5s ease-in-out infinite;pointer-events:none}
.nav{position:relative;z-index:2;height:64px;padding:0 40px;display:flex;align-items:center;gap:28px;background:#101113;border-bottom:1px solid rgba(235,230,220,0.08)}
.nav .logo{display:flex;align-items:center;gap:10px;flex:none}
.gem{width:10px;height:10px;background:#E3A455;transform:rotate(45deg);border-radius:2px}
.navlinks{display:flex;align-items:center;gap:6px;flex:1}
.navlink{padding:6px 14px;border-radius:8px;font-size:13px;color:#4E4A42}
.navlink.on{font-weight:600;background:rgba(227,164,85,0.12);color:#E3A455}
.userpill{display:flex;align-items:center;gap:9px;flex:none;padding:6px 12px;border:1px solid rgba(235,230,220,0.12);border-radius:99px}
.userpill .dot{width:8px;height:8px;background:#E3A455;transform:rotate(45deg);border-radius:1.5px}
.card{position:relative;background:#101113;border:1px solid rgba(235,230,220,0.09);border-radius:14px}
.klabel{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:10.5px;letter-spacing:2px;color:#6E6960}
.pageFoot{margin-top:30px;display:flex;justify-content:space-between;font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:10px;color:#4E4A42;letter-spacing:.5px}

.grid2{margin-top:26px;display:grid;grid-template-columns:340px 1fr;gap:24px;align-items:start}
.kv{display:flex;justify-content:space-between;font-size:12.5px}
.kv .k{color:#8B8578}
.kv .v{color:#B9B3A6}
.statCard{background:#101113;border:1px solid rgba(235,230,220,0.09);border-radius:14px;padding:20px 22px}
.chip{font-size:11px;color:#8B8578;cursor:pointer;border:1px solid rgba(235,230,220,0.14);border-radius:6px;padding:3px 8px}
.chip:hover{color:#E3A455;border-color:rgba(227,164,85,0.45)}
.linkish{font-size:11.5px;cursor:pointer}
@media (max-width:900px){
  .grid2{grid-template-columns:1fr}
  .cards3{grid-template-columns:1fr !important}
  .nav{padding:0 20px}
  .main{padding:32px 20px 48px !important}
}
</style>
</head>
<body>
<div class="bgGrid"></div>
<div class="bgGlow"></div>

<div class="nav">
  <div class="logo">
    <span class="gem"></span>
    <span style="font-size:15px;font-weight:600;letter-spacing:.3px">Vonish</span>
    <span class="mono" style="font-size:11.5px;color:#6E6960;letter-spacing:1px">agent</span>
  </div>
  <div class="navlinks">
    <span class="navlink">工作台</span>
    <span class="navlink on">账号</span>
  </div>
  <div class="userpill"><span class="dot"></span><span id="navName" style="font-size:12.5px;color:#B9B3A6">…</span></div>
</div>

<div class="main" style="position:relative;z-index:2;max-width:1040px;margin:0 auto;padding:44px 40px 64px">
  <div style="display:flex;align-items:baseline;gap:14px">
    <span style="font-size:21px;font-weight:600">账号</span>
    <span class="klabel">ACCOUNT · <span id="hdrId"></span></span>
  </div>

  <div id="pendingBanner" style="display:none;margin-top:18px;padding:12px 16px;border:1px solid rgba(227,164,85,0.4);border-radius:10px;background:rgba(227,164,85,0.07);font-size:12.5px;color:#E3A455;line-height:1.6">
    你的申请正在审核中 · 审核通过前部分功能与额度受限，通过后自动解除。
  </div>

  <div class="grid2">
    <div class="card" style="padding:26px 26px 22px">
      <span style="position:absolute;left:-4px;top:44px;width:8px;height:8px;border-radius:50%;border:1.5px solid rgba(227,164,85,0.55);background:#17181B;box-sizing:border-box"></span>
      <div style="display:flex;align-items:center;gap:16px">
        <div style="width:54px;height:54px;border-radius:14px;background:rgba(227,164,85,0.1);border:1px solid rgba(227,164,85,0.35);display:flex;align-items:center;justify-content:center;flex:none">
          <span style="width:16px;height:16px;background:#E3A455;transform:rotate(45deg);border-radius:2px"></span>
        </div>
        <div style="min-width:0">
          <div id="nameShow" style="display:flex;align-items:center;gap:10px">
            <span id="uName" style="font-size:18px;font-weight:600">…</span>
            <span class="chip" onclick="startEdit()">修改</span>
          </div>
          <div id="nameEdit" style="display:none;align-items:center;gap:8px">
            <input id="nameInput" class="inp" style="width:150px;height:34px;font-size:13.5px;border-color:rgba(227,164,85,0.5)">
            <span class="linkish" style="color:#E3A455;font-weight:600" onclick="saveName()">保存</span>
            <span class="linkish" style="color:#6E6960" onclick="cancelEdit()">取消</span>
          </div>
          <div id="uId" class="mono" style="margin-top:5px;font-size:11px;color:#6E6960"></div>
          <div id="nameMsg" class="ferr" style="margin-top:4px"></div>
        </div>
      </div>
      <div style="margin-top:22px;border-top:1px dashed rgba(235,230,220,0.1);padding-top:18px;display:flex;flex-direction:column;gap:12px">
        <div class="kv"><span class="k">状态</span><span class="v" style="display:flex;align-items:center;gap:7px;color:#EAE5DA"><span id="stDot" style="width:6px;height:6px;border-radius:50%;background:#E3A455"></span><span id="uStatus">…</span></span></div>
        <div class="kv"><span class="k">注册于</span><span class="v mono" id="uCreated" style="font-size:12px">—</span></div>
        <div class="kv"><span class="k">邮箱</span><span class="v mono" id="uEmail" style="font-size:12px">—</span></div>
      </div>
      <button type="button" onclick="doLogout()" style="margin-top:24px;width:100%;height:42px;border:1px solid rgba(255,107,125,0.35);border-radius:10px;background:transparent;color:#FF6B7D;font-size:13px;font-weight:600;cursor:pointer;font-family:inherit">退出账号</button>
    </div>

    <div style="display:flex;flex-direction:column;gap:24px">
      <div class="card" style="padding:24px 28px">
        <span style="position:absolute;left:-4px;top:36px;width:8px;height:8px;border-radius:50%;border:1.5px solid rgba(235,230,220,0.35);background:#17181B;box-sizing:border-box"></span>
        <div style="display:flex;justify-content:space-between;align-items:baseline">
          <span class="klabel">额度 · QUOTA</span>
          <span id="quotaUnit" class="mono" style="font-size:10px;color:#4E4A42"></span>
        </div>
        <div style="margin-top:14px;display:flex;align-items:baseline;gap:10px">
          <span id="qBalance" style="font-size:26px;font-weight:600">—</span>
          <span style="font-size:13px;color:#8B8578">余额</span>
        </div>
        <div id="qBarWrap" style="display:none;margin-top:14px;height:6px;border-radius:3px;background:rgba(235,230,220,0.08);overflow:hidden">
          <div id="qBar" style="width:0%;height:100%;border-radius:3px;background:#E3A455"></div>
        </div>
        <div id="qDaily" style="margin-top:10px;font-size:11.5px;color:#6E6960"></div>
      </div>

      <div class="cards3" style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:24px">
        <div class="statCard">
          <div class="klabel">接入调用</div>
          <div id="sCalls" style="margin-top:10px;font-size:24px;font-weight:600">—</div>
          <div style="margin-top:4px;font-size:11.5px;color:#6E6960">次 API 调用</div>
        </div>
        <div class="statCard">
          <div class="klabel">累计消耗</div>
          <div id="sTokens" style="margin-top:10px;font-size:24px;font-weight:600">—</div>
          <div style="margin-top:4px;font-size:11.5px;color:#6E6960">累计用量</div>
        </div>
        <div class="statCard">
          <div class="klabel">累计对话</div>
          <div style="margin-top:10px;font-size:24px;font-weight:600">—</div>
          <div style="margin-top:4px;font-size:11.5px;color:#6E6960">暂未接入</div>
        </div>
      </div>
    </div>
  </div>

  <div class="pageFoot"><span>account.vonish.dev · 已加密</span><span style="display:flex;align-items:center;gap:6px"><span style="width:5px;height:5px;border-radius:50%;background:#E3A455;animation:vnPulse 3s ease-in-out infinite"></span>会话受保护</span></div>
</div>

<script>
  // GET /web/account -> {id,username,email,status,role,created_at,
  //   quota:{balance,daily_limit,daily_used,unit}, usage:{api_calls,tokens_used,unit}}
  // Note: 累计对话/使用时长/按模型用量 are APP-side data not owned by account-service;
  // rendered as "—" (never fabricated).
  function el(id){ return document.getElementById(id); }
  var cur = null;
  function fmt(n){ return (n == null) ? '—' : Number(n).toLocaleString('en-US'); }
  function render(u){
    cur = u;
    el('navName').textContent = u.username || u.id;
    el('hdrId').textContent = u.id;
    el('uName').textContent = u.username || '—';
    el('uId').textContent = u.id;
    el('uEmail').textContent = u.email || '—';
    if(u.status === 'pending_review'){
      el('uStatus').textContent = '审核中';
      el('stDot').style.background = 'rgba(235,230,220,0.35)';
      el('pendingBanner').style.display = 'block';
    } else if(u.status === 'active'){
      el('uStatus').textContent = '正常';
      el('stDot').style.background = '#E3A455';
      el('pendingBanner').style.display = 'none';
    } else {
      el('uStatus').textContent = u.status;
      el('stDot').style.background = 'rgba(235,230,220,0.35)';
      el('pendingBanner').style.display = 'none';
    }
    if(u.created_at){
      var d = new Date(u.created_at);
      var days = Math.max(0, Math.floor((Date.now() - d.getTime()) / 86400000));
      var y = d.getFullYear(), mo = String(d.getMonth()+1).padStart(2,'0'), da = String(d.getDate()).padStart(2,'0');
      el('uCreated').textContent = y + '-' + mo + '-' + da + ' · ' + days + ' 天';
    } else {
      el('uCreated').textContent = '—';
    }
    var q = u.quota || {};
    el('qBalance').textContent = fmt(q.balance);
    el('quotaUnit').textContent = q.unit ? ('unit · ' + q.unit) : '';
    if(q.daily_limit != null && q.daily_limit > 0){
      var pct = Math.min(100, Math.round((q.daily_used || 0) / q.daily_limit * 100));
      el('qBarWrap').style.display = 'block';
      el('qBar').style.width = pct + '%';
      el('qDaily').textContent = '今日已用 ' + fmt(q.daily_used || 0) + ' / ' + fmt(q.daily_limit) + ' · ' + pct + '%';
    } else if(q.daily_limit === 0){
      el('qBarWrap').style.display = 'block';
      el('qBar').style.width = '100%';
      el('qDaily').textContent = '每日限额 0 · 暂不可消耗';
    } else {
      el('qBarWrap').style.display = 'none';
      el('qDaily').textContent = '今日已用 ' + fmt(q.daily_used || 0) + ' · 无每日限额';
    }
    var us = u.usage || {};
    el('sCalls').textContent = fmt(us.api_calls);
    el('sTokens').textContent = fmt(us.tokens_used);
  }
  (async function(){
    try{
      var r = await fetch('/web/account');
      if(r.status === 401){ location.href = '/'; return; }
      render(await r.json());
    }catch(e){ /* leave placeholders */ }
  })();
  function startEdit(){
    el('nameShow').style.display = 'none';
    el('nameEdit').style.display = 'flex';
    el('nameInput').value = (cur && cur.username) || '';
    el('nameMsg').textContent = '';
    el('nameInput').focus();
  }
  function cancelEdit(){
    el('nameShow').style.display = 'flex';
    el('nameEdit').style.display = 'none';
    el('nameMsg').textContent = '';
  }
  async function saveName(){
    var v = el('nameInput').value.trim();
    if(!/^[A-Za-z0-9_.-]{3,64}$/.test(v)){
      el('nameMsg').textContent = '用户名需为 3-64 位字母/数字/_.-'; return;
    }
    try{
      var r = await fetch('/web/account/username', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({username: v})});
      if(r.status === 401){ location.href = '/'; return; }
      if(!r.ok){
        var d = null; try{ d = await r.json(); }catch(e){}
        var code = d && d.detail && d.detail.code;
        el('nameMsg').textContent = code === 'username_taken' ? '该用户名已被占用'
          : '用户名需为 3-64 位字母/数字/_.-';
        return;
      }
      var d2 = await r.json();
      cur.username = d2.username;
      el('uName').textContent = d2.username;
      el('navName').textContent = d2.username;
      cancelEdit();
    }catch(e){ el('nameMsg').textContent = '保存失败，请重试'; }
  }
  el('nameInput') && el('nameInput').addEventListener('keydown', function(ev){
    if(ev.key === 'Enter') saveName();
    if(ev.key === 'Escape') cancelEdit();
  });
  async function doLogout(){
    try{ await fetch('/web/logout', {method:'POST'}); }catch(e){}
    location.href = '/';
  }
</script>
</body>
</html>
"""

# ── admin console (served at the salted CONFIG.admin_path) ──────────
ADMIN_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>管理台 · Vonish</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Noto+Sans+SC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#17181B;color:#EAE5DA;
  font-family:'Space Grotesk','Noto Sans SC','PingFang SC',-apple-system,'Microsoft YaHei',sans-serif}
.mono{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace}
input,textarea,button,select{font-family:inherit}
input::placeholder,textarea::placeholder{color:inherit;opacity:.35}
a{color:#E3A455;text-decoration:none}
.inp{width:100%;height:44px;padding:0 14px;background:rgba(235,230,220,0.05);
  border:1px solid rgba(235,230,220,0.1);border-radius:10px;color:#EAE5DA;font-size:13.5px;outline:none}
.inp:focus{border-color:rgba(227,164,85,0.65);box-shadow:0 0 0 3px rgba(227,164,85,0.14)}
.lbl{font-size:12px;letter-spacing:.5px;color:#8B8578}
.ferr{font-size:11.5px;color:#FF6B7D;min-height:0}
@media (prefers-reduced-motion:reduce){*{animation:none !important}}
@keyframes vnPulse{0%,100%{opacity:.25}50%{opacity:1}}
@keyframes vnDrift{0%{background-position:0 0}100%{background-position:120px -120px}}
@keyframes vnBreathe{0%,100%{transform:scale(1);opacity:.65}50%{transform:scale(1.06);opacity:1}}

.bgGrid{position:fixed;inset:-140px;background:repeating-linear-gradient(0deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(90deg,rgba(235,230,220,0.035) 0 1px,transparent 1px 24px),repeating-linear-gradient(0deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px),repeating-linear-gradient(90deg,rgba(235,230,220,0.055) 0 1px,transparent 1px 120px);animation:vnDrift 7.5s linear infinite;pointer-events:none}
.bgGlow{position:fixed;left:-280px;top:-400px;width:1150px;height:900px;border-radius:50%;background:radial-gradient(closest-side,rgba(227,164,85,0.06),transparent 72%);animation:vnBreathe 5s ease-in-out infinite;pointer-events:none}
.nav{position:relative;z-index:2;height:64px;padding:0 40px;display:flex;align-items:center;gap:28px;background:#101113;border-bottom:1px solid rgba(235,230,220,0.08)}
.nav .logo{display:flex;align-items:center;gap:10px;flex:none}
.gem{width:10px;height:10px;background:#E3A455;transform:rotate(45deg);border-radius:2px}
.navlinks{display:flex;align-items:center;gap:6px;flex:1}
.navlink{padding:6px 14px;border-radius:8px;font-size:13px;color:#4E4A42}
.navlink.on{font-weight:600;background:rgba(227,164,85,0.12);color:#E3A455}
.card{position:relative;background:#101113;border:1px solid rgba(235,230,220,0.09);border-radius:14px}
.klabel{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:10.5px;letter-spacing:2px;color:#6E6960}
.pageFoot{margin-top:30px;display:flex;justify-content:space-between;font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:10px;color:#4E4A42;letter-spacing:.5px}

.tabbar{margin-top:24px;display:flex;flex-wrap:wrap;gap:8px}
.tabbtn{padding:8px 16px;border-radius:9px;font-size:12.5px;color:#8B8578;cursor:pointer;border:1px solid transparent}
.tabbtn:hover{color:#EAE5DA}
.tabbtn.on{color:#E3A455;font-weight:600;background:rgba(227,164,85,0.1);border-color:rgba(227,164,85,0.35)}
.panel{display:none;margin-top:22px}
.panel.on{display:block}
.statGrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:14px}
.stat{background:#101113;border:1px solid rgba(235,230,220,0.09);border-radius:12px;padding:16px 18px}
.stat .n{font-size:24px;font-weight:600;color:#EAE5DA}
.stat .l{font-size:11.5px;color:#8B8578;margin-top:3px}
.bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:14px}
.bar .inp{width:auto;flex:1;min-width:140px;height:38px;font-size:13px}
.abtn{height:38px;padding:0 16px;border:1px solid rgba(227,164,85,0.45);border-radius:9px;background:rgba(227,164,85,0.08);color:#E3A455;font-size:12.5px;font-weight:600;cursor:pointer;white-space:nowrap;font-family:inherit}
.abtn:hover{background:rgba(227,164,85,0.16)}
.abtn.solid{border:none;background:#E3A455;color:#241708}
.abtn.solid:hover{background:#F0B96B}
.abtn.ghost{border-color:rgba(235,230,220,0.14);background:transparent;color:#B9B3A6}
.abtn.ghost:hover{border-color:rgba(235,230,220,0.3)}
.abtn.danger{border-color:rgba(255,107,125,0.4);background:transparent;color:#FF6B7D}
.abtn.danger:hover{background:rgba(255,107,125,0.08)}
.abtn.armed{border:none;background:#FF6B7D;color:#2A0E13;font-weight:700}
.abtn.armed:hover{background:#FF8896}
.abtn.dim{border-color:rgba(235,230,220,0.1);background:transparent;color:#4E4A42;cursor:default}
.sbtn{height:30px;padding:0 12px;border:1px solid rgba(235,230,220,0.14);border-radius:7px;background:transparent;color:#B9B3A6;font-size:12px;cursor:pointer;white-space:nowrap;font-family:inherit}
.sbtn:hover{border-color:rgba(227,164,85,0.5);color:#E3A455}
.sbtn.warn{color:#FF6B7D}
.sbtn.warn:hover{border-color:rgba(255,107,125,0.5);color:#FF6B7D}
.sbtn.go{color:#E3A455}
.tbl{width:100%;border-collapse:collapse;font-size:12.5px}
.tbl th{text-align:left;padding:0 10px;height:44px;font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:10px;letter-spacing:1.5px;color:#6E6960;font-weight:500;border-bottom:1px solid rgba(235,230,220,0.08)}
.tbl td{text-align:left;padding:10px;border-bottom:1px solid rgba(235,230,220,0.05);vertical-align:middle;color:#B9B3A6}
.tbl tr.rowhov:hover td{background:rgba(235,230,220,0.025)}
.ck{width:15px;height:15px;border-radius:4px;border:1.5px solid rgba(235,230,220,0.3);box-sizing:border-box;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;font-size:10px;font-weight:700}
.ck.on{background:#E3A455;border-color:#E3A455;color:#241708}
.msg{font-size:12.5px;margin:8px 0;min-height:16px}
.msg.err{color:#FF6B7D}
.msg.ok{color:#E3A455}
.detail{border-top:1px dashed rgba(235,230,220,0.1);background:rgba(235,230,220,0.02);padding:18px 20px;display:grid;grid-template-columns:1fr 1fr;gap:28px}
.detail .klabel{margin-bottom:10px;display:block}
.dkv{display:flex;justify-content:space-between;max-width:400px;font-size:12.5px;padding:3px 0}
.dkv .k{color:#8B8578}
.dkv .v{font-family:'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace;font-size:12px;color:#B9B3A6;word-break:break-all;text-align:right}
.appcard{background:#101113;border:1px solid rgba(235,230,220,0.09);border-radius:12px;padding:18px 20px;margin-bottom:14px}
.qa{margin-top:10px;font-size:12.5px;line-height:1.6}
.qa .q{color:#6E6960;font-size:11px;letter-spacing:.5px}
.qa .a{color:#EAE5DA;white-space:pre-wrap;word-break:break-word}
.tempbox{margin-top:14px;background:rgba(227,164,85,0.05);border:1px dashed rgba(227,164,85,0.45);border-radius:12px;padding:16px 20px}
.minp{height:34px;padding:0 10px;background:rgba(235,230,220,0.05);border:1px solid rgba(235,230,220,0.12);border-radius:8px;color:#EAE5DA;font-size:12.5px;outline:none}
.minp:focus{border-color:rgba(227,164,85,0.6)}
@media (max-width:900px){
  .nav{padding:0 20px}
  .detail{grid-template-columns:1fr}
}
</style>
</head>
<body>
<div class="bgGrid"></div>
<div class="bgGlow"></div>

<div class="nav">
  <div class="logo">
    <span class="gem"></span>
    <span style="font-size:15px;font-weight:600;letter-spacing:.3px">Vonish</span>
    <span class="mono" style="font-size:11.5px;color:#6E6960;letter-spacing:1px">agent</span>
  </div>
  <div class="navlinks">
    <span class="navlink on">管理台</span>
  </div>
  <button class="sbtn warn" onclick="adminLogout()">退出</button>
</div>

<div style="position:relative;z-index:2;max-width:1240px;margin:0 auto;padding:40px 40px 64px">
  <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">
    <span style="font-size:21px;font-weight:600">管理</span>
    <span class="klabel">SERVER ACCOUNTS · <span id="statLine">…</span></span>
  </div>

  <div class="tabbar" id="tabs">
    <span class="tabbtn on" data-tab="overview" onclick="switchTab('overview')">总览</span>
    <span class="tabbtn" data-tab="users" onclick="switchTab('users')">用户</span>
    <span class="tabbtn" data-tab="apps" onclick="switchTab('apps')">申请<span id="appBadge" class="mono" style="margin-left:6px;font-size:10.5px;color:#E3A455"></span></span>
  </div>

  <!-- 总览 -->
  <div class="panel on" id="p_overview">
    <div class="msg" id="m_overview"></div>
    <div class="statGrid" id="overviewGrid"></div>
  </div>

  <!-- 用户 -->
  <div class="panel" id="p_users">
    <div class="bar">
      <input id="userQ" class="inp" placeholder="搜索用户名 / 邮箱">
      <button class="abtn ghost" onclick="loadUsers()">搜索</button>
      <div style="flex:1"></div>
      <button class="abtn" id="b_openCreate" onclick="toggleCreate(true)">+ 批量创建</button>
      <button class="abtn dim" id="b_del" onclick="delClick()">删除所选</button>
    </div>

    <div id="createPanel" style="display:none;margin-bottom:14px;background:#101113;border:1px dashed rgba(227,164,85,0.4);border-radius:12px;padding:14px 18px;align-items:center;gap:14px;flex-wrap:wrap">
      <span style="font-size:12.5px;color:#B9B3A6">批量创建账号</span>
      <span style="font-size:12px;color:#6E6960">数量</span>
      <input id="createCount" class="minp mono" type="number" value="3" min="1" max="20" style="width:70px">
      <span style="font-size:11.5px;color:#6E6960">创建即可用 · 自动生成用户名与临时密码</span>
      <div style="flex:1"></div>
      <button class="abtn solid" style="height:34px" onclick="doCreate()">创建</button>
      <span class="sbtn" style="border:none;background:none;padding:0" onclick="toggleCreate(false)">取消</span>
    </div>

    <div id="createdBox" style="display:none" class="tempbox">
      <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
        <span style="font-size:12.5px;color:#E3A455;font-weight:600">创建成功 · 临时密码仅显示这一次，请立即复制保存</span>
        <div style="flex:1"></div>
        <button class="sbtn go" onclick="copyCreated()">复制全部</button>
        <button class="sbtn" onclick="closeCreated()">关闭</button>
      </div>
      <div id="createdList" class="mono" style="margin-top:12px;font-size:12.5px;line-height:2;color:#EAE5DA"></div>
    </div>

    <div class="msg" id="m_users"></div>
    <div class="card" style="overflow:auto">
      <table class="tbl">
        <thead><tr>
          <th style="width:44px"><span class="ck" id="ckAll" onclick="toggleAll()"></span></th>
          <th>用户名</th><th>ID</th><th>状态</th><th>角色</th><th>余额</th><th>日限 / 已用</th><th style="width:76px"></th>
        </tr></thead>
        <tbody id="usersBody"></tbody>
      </table>
    </div>
  </div>

  <!-- 申请审核队列 -->
  <div class="panel" id="p_apps">
    <div class="bar">
      <span style="font-size:12.5px;color:#8B8578">待审核的注册申请 · 通过=转正式账号 · 拒绝=删除账号（申请记录留档）</span>
      <div style="flex:1"></div>
      <button class="abtn ghost" onclick="loadApps()">刷新</button>
    </div>
    <div class="msg" id="m_apps"></div>
    <div id="appsList"></div>
  </div>

  <div class="pageFoot"><span>勾选后可批量删除；删除需二次确认 · account.vonish.dev · 已加密</span><span style="display:flex;align-items:center;gap:6px"><span style="width:5px;height:5px;border-radius:50%;background:#E3A455;animation:vnPulse 3s ease-in-out infinite"></span>会话受保护</span></div>
</div>

<script>
  // Every admin fetch is built as __ADMIN_BASE__ + path; the server replaces
  // __ADMIN_BASE__ with the salted admin path at serve time.
  var ADMIN_BASE = "__ADMIN_BASE__";
  var STATUS_ZH = {active:'正常', disabled:'已禁用', pending_review:'审核中', claiming:'待认领'};

  function el(id){ return document.getElementById(id); }
  function setMsg(id, text, ok){ var m = el(id); if(!m) return;
    m.className = 'msg ' + (ok ? 'ok' : 'err'); m.textContent = text || ''; }
  function clearNode(n){ while(n.firstChild) n.removeChild(n.firstChild); }
  function td(text, mono){ var c = document.createElement('td');
    if(mono) c.className = 'mono'; c.textContent = text == null ? '—' : String(text); return c; }
  function mkBtn(label, cls, fn){ var b = document.createElement('button');
    b.className = 'sbtn' + (cls ? ' ' + cls : ''); b.textContent = label; b.onclick = fn; return b; }
  function fmtDate(iso){ if(!iso) return '—'; return String(iso).slice(0, 16).replace('T', ' '); }

  async function api(path, opts){
    var o = Object.assign({headers:{}}, opts || {});
    if(o.body && typeof o.body !== 'string'){ o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(o.body); }
    var r = await fetch(ADMIN_BASE + path, o);
    if(r.status === 401){ location.href = '/'; throw 'unauthorized'; }
    if(!r.ok){ var d = null; try{ d = await r.json(); }catch(e){}
      throw (d && d.detail && d.detail.message) || (d && d.detail && typeof d.detail === 'string' ? d.detail : null) || ('HTTP ' + r.status); }
    if(r.status === 204) return null;
    try{ return await r.json(); }catch(e){ return null; }
  }
  function post(path, body){ return api(path, {method:'POST', body: body || {}}); }

  function switchTab(name){
    document.querySelectorAll('#tabs .tabbtn').forEach(function(t){
      t.classList.toggle('on', t.getAttribute('data-tab') === name); });
    document.querySelectorAll('.panel').forEach(function(p){ p.classList.remove('on'); });
    var panel = el('p_' + name); if(panel) panel.classList.add('on');
    var loader = LOADERS[name]; if(loader) loader();
  }
  async function adminLogout(){ try{ await post('/logout', {}); }catch(e){} location.href = '/'; }

  // ── overview: GET /overview ─────────────────────────────────────────────
  async function loadOverview(){
    setMsg('m_overview', '', true);
    try{
      var d = await api('/overview');
      var g = el('overviewGrid'); clearNode(g);
      var stat = function(n, l){ var box = document.createElement('div'); box.className = 'stat';
        var nn = document.createElement('div'); nn.className = 'n'; nn.textContent = String(n);
        var ll = document.createElement('div'); ll.className = 'l'; ll.textContent = l;
        box.appendChild(nn); box.appendChild(ll); g.appendChild(box); };
      var u = d.users || {}, a = d.applications || {};
      stat(u.total != null ? u.total : 0, '用户总数');
      stat(u.active != null ? u.active : 0, '活跃');
      stat(u.pending_review != null ? u.pending_review : 0, '审核中');
      stat(u.claiming != null ? u.claiming : 0, '待认领');
      stat(u.disabled != null ? u.disabled : 0, '已禁用');
      stat(u.admins != null ? u.admins : 0, '管理员');
      stat(a.pending != null ? a.pending : 0, '待处理申请');
      el('statLine').textContent = (u.total || 0) + ' 个账号 · 正常 ' + (u.active || 0)
        + ' · 审核中 ' + (u.pending_review || 0) + ' · 已禁用 ' + (u.disabled || 0);
      el('appBadge').textContent = (a.pending > 0) ? String(a.pending) : '';
    }catch(e){ setMsg('m_overview', String(e), false); }
  }

  // ── users: GET /users?q=&limit= · GET /users/{id} · POST username/status/limit/reset-password
  //    POST /users/batch-create {count} · POST /users/batch-delete {user_ids} ─
  var USERS = [];
  var SELECTED = {};
  var EXPANDED = null;
  var delArmed = false, delTimer = null;

  function refreshDelBtn(){
    var n = Object.keys(SELECTED).length;
    var b = el('b_del');
    if(n === 0){ b.className = 'abtn dim'; b.textContent = '删除所选'; delArmed = false; }
    else if(!delArmed){ b.className = 'abtn danger'; b.textContent = '删除所选 (' + n + ')'; }
    else { b.className = 'abtn armed'; b.textContent = '确认删除 ' + n + ' 个?'; }
  }
  function delClick(){
    // Two-step confirm per red line: first click arms, second click (within
    // the 3s window) actually calls batch-delete.
    var ids = Object.keys(SELECTED);
    if(ids.length === 0) return;
    if(!delArmed){
      delArmed = true; refreshDelBtn();
      clearTimeout(delTimer);
      delTimer = setTimeout(function(){ delArmed = false; refreshDelBtn(); }, 3000);
      return;
    }
    clearTimeout(delTimer); delArmed = false;
    (async function(){
      try{
        var d = await post('/users/batch-delete', {user_ids: ids});
        SELECTED = {}; refreshDelBtn();
        setMsg('m_users', '已删除 ' + (d && d.deleted != null ? d.deleted : ids.length) + ' 个账号', true);
        loadUsers(); loadOverview();
      }catch(e){ setMsg('m_users', String(e), false); refreshDelBtn(); }
    })();
  }
  function toggleAll(){
    var all = USERS.length > 0 && USERS.every(function(u){ return SELECTED[u.id]; });
    SELECTED = {};
    if(!all) USERS.forEach(function(u){ SELECTED[u.id] = true; });
    delArmed = false;
    renderUsers(); refreshDelBtn();
  }
  function toggleCk(id){
    if(SELECTED[id]) delete SELECTED[id]; else SELECTED[id] = true;
    delArmed = false;
    renderUsers(); refreshDelBtn();
  }
  function toggleCreate(show){
    el('createPanel').style.display = show ? 'flex' : 'none';
    el('b_openCreate').style.display = show ? 'none' : '';
  }
  async function doCreate(){
    var n = parseInt(el('createCount').value, 10);
    if(isNaN(n) || n < 1 || n > 20){ setMsg('m_users', '数量需为 1-20 的整数', false); return; }
    try{
      var d = await post('/users/batch-create', {count: n});
      toggleCreate(false);
      var list = el('createdList'); clearNode(list);
      (d.created || []).forEach(function(c){
        var line = document.createElement('div');
        // textContent only — c.username / c.temp_password are server-generated
        // but still rendered safely, never via innerHTML.
        line.textContent = c.username + '    ' + c.temp_password;
        list.appendChild(line);
      });
      el('createdBox').dataset.plain = (d.created || []).map(function(c){
        return c.username + '\\t' + c.temp_password; }).join('\\n');
      el('createdBox').style.display = 'block';
      setMsg('m_users', '', true);
      loadUsers(); loadOverview();
    }catch(e){ setMsg('m_users', String(e), false); }
  }
  function copyCreated(){
    var text = el('createdBox').dataset.plain || '';
    if(navigator.clipboard && navigator.clipboard.writeText){
      navigator.clipboard.writeText(text).then(
        function(){ setMsg('m_users', '已复制到剪贴板', true); },
        function(){ setMsg('m_users', '复制失败，请手动选择复制', false); });
    } else { setMsg('m_users', '当前环境不支持自动复制，请手动选择复制', false); }
  }
  function closeCreated(){
    if(!confirm('关闭后临时密码将无法再次查看，确认已保存?')) return;
    el('createdBox').style.display = 'none';
    el('createdBox').dataset.plain = '';
    clearNode(el('createdList'));
  }

  async function loadUsers(){
    setMsg('m_users', '', true);
    try{
      var q = el('userQ').value || '';
      USERS = await api('/users?q=' + encodeURIComponent(q) + '&limit=200') || [];
      renderUsers();
    }catch(e){ setMsg('m_users', String(e), false); }
  }
  function renderUsers(){
    var body = el('usersBody'); clearNode(body);
    var allOn = USERS.length > 0 && USERS.every(function(u){ return SELECTED[u.id]; });
    var ckAll = el('ckAll');
    ckAll.className = 'ck' + (allOn ? ' on' : '');
    ckAll.textContent = allOn ? '✓' : '';
    USERS.forEach(function(u){
      var tr = document.createElement('tr'); tr.className = 'rowhov';
      var ckTd = document.createElement('td');
      var ck = document.createElement('span');
      ck.className = 'ck' + (SELECTED[u.id] ? ' on' : '');
      ck.textContent = SELECTED[u.id] ? '✓' : '';
      ck.onclick = function(){ toggleCk(u.id); };
      ckTd.appendChild(ck); tr.appendChild(ckTd);
      var nameTd = td(u.username || '（未设定）'); nameTd.style.color = '#EAE5DA'; tr.appendChild(nameTd);
      var idTd = td(u.id, true); idTd.style.fontSize = '11px'; idTd.style.color = '#6E6960'; tr.appendChild(idTd);
      var stTd = document.createElement('td');
      var dot = document.createElement('span');
      dot.style.cssText = 'display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:7px;vertical-align:1px;background:'
        + (u.status === 'active' ? '#E3A455' : (u.status === 'disabled' ? '#FF6B7D' : 'rgba(235,230,220,0.3)'));
      stTd.appendChild(dot);
      var stTx = document.createElement('span'); stTx.textContent = STATUS_ZH[u.status] || u.status;
      stTd.appendChild(stTx); tr.appendChild(stTd);
      tr.appendChild(td(u.role === 'admin' ? '管理员' : '用户'));
      tr.appendChild(td(u.balance, true));
      tr.appendChild(td((u.daily_limit == null ? '∞' : u.daily_limit) + ' / ' + (u.daily_used != null ? u.daily_used : 0), true));
      var opTd = document.createElement('td'); opTd.style.textAlign = 'right';
      var tg = document.createElement('span');
      tg.style.cssText = 'font-size:12px;cursor:pointer;color:'
        + (EXPANDED === u.id ? '#E3A455' : '#8B8578');
      tg.textContent = EXPANDED === u.id ? '收起 ▴' : '详情 ▾';
      tg.onclick = function(){ toggleExpand(u.id); };
      opTd.appendChild(tg); tr.appendChild(opTd);
      body.appendChild(tr);
      if(EXPANDED === u.id){
        var dtr = document.createElement('tr');
        var dtd = document.createElement('td'); dtd.colSpan = 8; dtd.style.padding = '0';
        var box = document.createElement('div'); box.className = 'detail'; box.id = 'detail_' + u.id;
        var loading = document.createElement('div'); loading.style.cssText = 'font-size:12px;color:#6E6960';
        loading.textContent = '加载详情…'; box.appendChild(loading);
        dtd.appendChild(box); dtr.appendChild(dtd); body.appendChild(dtr);
        fillDetail(u.id);
      }
    });
  }
  function toggleExpand(id){ EXPANDED = (EXPANDED === id) ? null : id; renderUsers(); }
  async function fillDetail(id){
    // GET /users/{id} -> detail + usage + recent_audit
    var box = el('detail_' + id); if(!box) return;
    var d;
    try{ d = await api('/users/' + id); }
    catch(e){ clearNode(box); var er = document.createElement('div'); er.className = 'msg err';
      er.textContent = String(e); box.appendChild(er); return; }
    clearNode(box);

    var left = document.createElement('div');
    var lt = document.createElement('span'); lt.className = 'klabel'; lt.textContent = '账号信息';
    left.appendChild(lt);
    var kv = function(k, v){ var row = document.createElement('div'); row.className = 'dkv';
      var ks = document.createElement('span'); ks.className = 'k'; ks.textContent = k;
      var vs = document.createElement('span'); vs.className = 'v'; vs.textContent = v == null ? '—' : String(v);
      row.appendChild(ks); row.appendChild(vs); left.appendChild(row); };
    kv('ID', d.id);
    kv('邮箱', d.email);
    kv('注册于', fmtDate(d.created_at));
    kv('接入调用', (d.usage && d.usage.api_calls != null ? d.usage.api_calls : 0) + ' 次');
    kv('累计消耗', d.usage && d.usage.tokens_used != null ? d.usage.tokens_used : 0);
    var at = document.createElement('span'); at.className = 'klabel';
    at.style.cssText = 'display:block;margin-top:16px;margin-bottom:8px'; at.textContent = '最近审计';
    left.appendChild(at);
    var evs = d.recent_audit || [];
    if(evs.length === 0){ var none = document.createElement('div');
      none.style.cssText = 'font-size:12px;color:#4E4A42'; none.textContent = '暂无记录'; left.appendChild(none); }
    evs.slice(0, 6).forEach(function(a){
      var row = document.createElement('div'); row.className = 'mono';
      row.style.cssText = 'font-size:11px;color:#6E6960;padding:2px 0';
      row.textContent = fmtDate(a.created_at) + '  ' + a.event + (a.ip ? ('  ' + a.ip) : '');
      left.appendChild(row);
    });
    box.appendChild(left);

    var right = document.createElement('div');
    var rt = document.createElement('span'); rt.className = 'klabel'; rt.textContent = '变更';
    right.appendChild(rt);
    var dmsg = document.createElement('div'); dmsg.className = 'msg';

    var mkField = function(labelText, inputEl, btnText, fn){
      var wrap = document.createElement('div'); wrap.style.cssText = 'margin-top:10px';
      var lb = document.createElement('div'); lb.style.cssText = 'font-size:11.5px;color:#8B8578'; lb.textContent = labelText;
      var row = document.createElement('div'); row.style.cssText = 'margin-top:6px;display:flex;gap:10px;align-items:center;flex-wrap:wrap';
      row.appendChild(inputEl);
      var b = document.createElement('button'); b.className = 'sbtn go'; b.textContent = btnText; b.onclick = fn;
      row.appendChild(b);
      wrap.appendChild(lb); wrap.appendChild(row);
      return wrap;
    };
    var dsay = function(t, ok){ dmsg.className = 'msg ' + (ok ? 'ok' : 'err'); dmsg.textContent = t; };

    // POST /users/{id}/username {username}
    var nameIn = document.createElement('input'); nameIn.className = 'minp';
    nameIn.style.width = '180px'; nameIn.value = d.username || '';
    right.appendChild(mkField('用户名', nameIn, '保存', async function(){
      var v = nameIn.value.trim();
      if(!/^[A-Za-z0-9_.-]{3,64}$/.test(v)){ dsay('用户名需为 3-64 位字母/数字/_.-', false); return; }
      try{ await post('/users/' + id + '/username', {username: v}); dsay('已保存', true); loadUsers(); }
      catch(e){ dsay(String(e), false); }
    }));

    // POST /users/{id}/limit {daily_limit}
    var limIn = document.createElement('input'); limIn.className = 'minp mono'; limIn.type = 'number';
    limIn.style.width = '140px'; limIn.value = d.daily_limit == null ? '' : String(d.daily_limit);
    limIn.placeholder = '留空 = 不限';
    right.appendChild(mkField('每日限额', limIn, '设置', async function(){
      var raw = limIn.value.trim(); var v = null;
      if(raw !== ''){ v = parseInt(raw, 10); if(isNaN(v) || v < 0){ dsay('限额需为非负整数或留空', false); return; } }
      try{ await post('/users/' + id + '/limit', {daily_limit: v}); dsay('已设置', true); loadUsers(); }
      catch(e){ dsay(String(e), false); }
    }));

    // POST /users/{id}/reset-password {password}
    var pwIn = document.createElement('input'); pwIn.className = 'minp mono';
    pwIn.style.width = '180px'; pwIn.placeholder = '新密码（至少 8 位）'; pwIn.autocomplete = 'off';
    right.appendChild(mkField('重置密码 · 所有设备将被下线', pwIn, '重置', async function(){
      var v = pwIn.value;
      if(v.length < 8){ dsay('密码至少 8 位', false); return; }
      if(!confirm('确认重置该账号的密码？其所有会话将被强制下线。')) return;
      try{ await post('/users/' + id + '/reset-password', {password: v}); pwIn.value = ''; dsay('已重置', true); }
      catch(e){ dsay(String(e), false); }
    }));

    // POST /users/{id}/status {status: active|disabled}
    var btnRow = document.createElement('div');
    btnRow.style.cssText = 'margin-top:16px;display:flex;gap:10px;flex-wrap:wrap';
    var disabled = d.status === 'disabled';
    btnRow.appendChild(mkBtn(disabled ? '解封' : '封禁', disabled ? 'go' : 'warn', async function(){
      if(!confirm('确认将该账号设为 ' + (disabled ? '正常' : '禁用') + ' ?')) return;
      try{ await post('/users/' + id + '/status', {status: disabled ? 'active' : 'disabled'});
        loadUsers(); EXPANDED = id; }
      catch(e){ dsay(String(e), false); }
    }));
    right.appendChild(btnRow);
    right.appendChild(dmsg);
    box.appendChild(right);
  }

  // ── review queue: GET /applications?status=pending · approve · reject ────
  function humanAge(sec){
    if(sec == null) return '';
    if(sec < 3600) return Math.max(1, Math.round(sec / 60)) + ' 分钟前';
    if(sec < 86400) return Math.round(sec / 3600) + ' 小时前';
    return Math.round(sec / 86400) + ' 天前';
  }
  async function loadApps(){
    setMsg('m_apps', '', true);
    try{
      var rows = await api('/applications?status=pending') || [];
      var list = el('appsList'); clearNode(list);
      el('appBadge').textContent = rows.length > 0 ? String(rows.length) : '';
      if(rows.length === 0){
        var none = document.createElement('div');
        none.style.cssText = 'font-size:12.5px;color:#4E4A42;padding:24px 4px';
        none.textContent = '当前没有待审核的申请。';
        list.appendChild(none); return;
      }
      rows.forEach(function(a){
        var card = document.createElement('div'); card.className = 'appcard';
        var head = document.createElement('div');
        head.style.cssText = 'display:flex;align-items:center;gap:12px;flex-wrap:wrap';
        var idsp = document.createElement('span'); idsp.className = 'mono';
        idsp.style.cssText = 'font-size:11px;color:#6E6960';
        idsp.textContent = a.id;
        var when = document.createElement('span');
        when.style.cssText = 'font-size:11.5px;color:#8B8578';
        when.textContent = fmtDate(a.created_at) + ' · ' + humanAge(a.age_seconds);
        var ust = document.createElement('span');
        ust.style.cssText = 'font-size:11.5px;color:#B9B3A6';
        if(a.user){
          ust.textContent = '账号：' + (a.user.username || '未完成设定') + ' · ' + (STATUS_ZH[a.user.status] || a.user.status);
        } else { ust.textContent = '账号：已不存在'; }
        var sp = document.createElement('div'); sp.style.flex = '1';
        head.appendChild(idsp); head.appendChild(when); head.appendChild(ust); head.appendChild(sp);
        var ok = document.createElement('button'); ok.className = 'abtn solid'; ok.style.height = '32px';
        ok.textContent = '通过';
        ok.onclick = async function(){
          if(!confirm('确认通过该申请？账号将转为正式并解除限额。')) return;
          try{ await post('/applications/' + a.id + '/approve', {}); loadApps(); loadOverview(); }
          catch(e){ setMsg('m_apps', String(e), false); }
        };
        var no = document.createElement('button'); no.className = 'abtn danger'; no.style.height = '32px';
        no.textContent = '拒绝';
        no.onclick = async function(){
          var note = prompt('拒绝备注（可空，仅留档）：');
          if(note === null) return;
          if(!confirm('确认拒绝？该账号将被删除（申请记录留档），不可恢复。')) return;
          try{ await post('/applications/' + a.id + '/reject', {note: note || null}); loadApps(); loadOverview(); }
          catch(e){ setMsg('m_apps', String(e), false); }
        };
        head.appendChild(ok); head.appendChild(no);
        card.appendChild(head);
        var qa = function(q, aText){
          var wrap = document.createElement('div'); wrap.className = 'qa';
          var qd = document.createElement('div'); qd.className = 'q'; qd.textContent = q;
          var ad = document.createElement('div'); ad.className = 'a';
          ad.textContent = (aText == null || aText === '') ? '—' : String(aText);
          wrap.appendChild(qd); wrap.appendChild(ad); card.appendChild(wrap);
        };
        qa('你是谁', a.who_are_you);
        qa('和开发者的关系', a.relationship_to_developer);
        qa('从哪了解到项目', a.how_did_you_hear);
        qa('其他', a.other);
        list.appendChild(card);
      });
    }catch(e){ setMsg('m_apps', String(e), false); }
  }

  var LOADERS = {overview:loadOverview, users:loadUsers, apps:loadApps};
  loadOverview();
</script>
</body>
</html>
"""
