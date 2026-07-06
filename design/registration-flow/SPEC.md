# 注册系统 · 双通道 + 令牌两段式 · 加固 SPEC

> 来源:4 面威胁建模(令牌生命周期 / 枚举+暗门 / 待审队列 / 前端会话CSRF)+ 合成。
> 已针对 account-service 真实代码(FastAPI + SQLAlchemy async + SQLite WAL)设计,保留隐藏管理指令暗门。
> Owner 已锁三决策:**D1** 两通道统一走令牌 · **D2** 申请账号纯人工审核、批准=永久/拒绝=删除、不自动删 · **D3** 令牌走短时效一次性 httpOnly cookie 自动跳转。

---

## 0. 一句话流程

```
通道一(邀请码):输邀请码 → 校验并消耗 → 建 claiming 用户 + 发 claim 令牌 ─┐
通道二(申请表单):填 4 项 → 建 claiming 用户 + 申请入队(pending) + 发令牌 ─┤
                                                                              ↓
        令牌塞进短时效一次性 httpOnly cookie(SameSite=strict, path=/web/claim)→ 自动跳 /web/claim
                                                                              ↓
      设定页:设「用户名 + 密码」→ POST /web/claim 原子消耗令牌 → 账号激活
                                                                              ↓
        邀请通道 → active(正式)     申请通道 → pending_review(可用但受限,等人工)
                                                                              ↓
                                       回登录页,正常登录
```

## 1. 账号状态机(User.status)

| 状态 | 含义 | 能力 |
|---|---|---|
| `claiming` | 令牌未兑现的空壳(username/email/password 全 NULL,仅为锚住令牌 FK) | **不能登录、不能拿任何 token**;唯一出路是凭一次性 cookie 完成设定页 |
| `active` | 正式账号(邀请通道兑现后,或申请被批准) | 全功能 |
| `pending_review` | 申请通道账号,待人工审 | **可登录、可用,但受限**:网关令牌短时效 + 起步配额(daily_limit 小、balance=0、绝不自动充值)→ 审核前烧不动付费额度 |
| `disabled` | 封禁/硬锁 | 全线拒绝(现有 set_user_status 已在禁用时吊销 refresh token) |

**转移**:两通道都从 `claiming` 起步 → 设定页成功后 邀请→`active` / 申请→`pending_review` → 管理员批准→`active` / 拒绝→删号。bypass 暗门指令仍直接建 `active`(不走两段式)。

**三处状态闸口从 `!= 'active'` 改白名单 `{active, pending_review}`**(放行 pending_review,继续挡住 disabled + claiming):
- `get_web_user`(web.py:82)
- `get_current_user`(deps.py:46,disabled 仍回专门的 403 account_disabled)
- `service.authenticate`(service.py:100,只拒 disabled;claiming 无密码本就过不了)
- `require_admin`(deps.py:54)**额外**断言 `status=='active'` → pending_review 永不能当管理员。
- ⚠️ 不能改成黑名单(会误放 disabled)。

## 2. 令牌(claim token)生命周期

**完全复用现有 VerificationToken 惯用法**,purpose 新增 `account_claim`:
- **铸造**:`raw = secrets.token_urlsafe(32)`;库里只存 `sha256(raw)`,raw 只交浏览器一次。expires_at = now + `claim_ttl_minutes`(默认 15)。邀请通道存 `invite_code`(供退座),申请通道为 NULL。**每个 claiming 用户只允许一枚活令牌**(铸新前删旧未用的)。
- **投递(D3)**:专用 cookie(**不是** `_set_session`)——`name=vonish_claim, httponly, secure, samesite=strict, path=/web/claim, max_age=claim_ttl*60`。绝不进 URL/query/history。
- **消耗(原子单次)**:`UPDATE verification_tokens SET used_at=:now WHERE token_hash=:h AND used_at IS NULL AND purpose='account_claim' AND expires_at>:now`,**仅当 rowcount==1 才继续**。WAL 单写串行化两个并发 POST,输家 rowcount=0。用户名/密码写入 + 状态提升 + 建会话,同一事务提交。目标用户只从令牌行的 user_id 取,绝不信客户端。
- **单次强制**:回退键重发/重放 cookie 撞 used_at≠NULL → rowcount=0 → 通用错误。每令牌尝试计数(~5 次)后强制作废,防高速枚举。
- **cookie 清理**:POST /web/claim 成功或终态失败都 delete_cookie。
- **弃单回收(reaper)**:过期未兑现的令牌 + 其 claiming 用户由 reaper 删除;邀请通道令牌过期未用 → `UPDATE invite_codes SET uses=uses-1 WHERE code=:c AND uses>0` 退座(同事务、幂等);已 used 的绝不退。合法重试(同邀请码窗口内再来)→ 删旧未用令牌并退座再铸新,不锁座。

## 3. 端点契约

| 方法 · 路径 | 行为要点 | 限流 |
|---|---|---|
| `POST /web/register` | **暗门分发逐字不变**(见 §5);仅路径(c)改接两段式:consume_invite → 建 claiming 用户 → 发令牌 → 设 claim cookie → `200 {ok, redirect:'/web/claim'}`。username/email 不再在此建号(容忍但忽略,不破坏前端契约)。所有失败仍走同一通用 `400 invite_invalid`。 | 5/hour(保留);匹配到 admin/bypass 指令**不消耗**邀请桶(防探针 DoS 掉管理员唯一入口);错密码路径仍计数+审计 |
| `POST /web/apply` | **新**。Body 仅 4 个自由文本(each Optional, max 500),**绝无 invite_code/box 字段**(杜绝第二暗门面)。CSRF:Origin/Referer 白名单。flag `pending_intake_enabled` 关闭时回**与 registration_disabled 完全相同**的通用 403。成功:建 claiming 用户 + applications 行(pending)+ 发令牌 + 设 cookie → **与 /web/register 路径(c) 逐字节相同的成功体**(观察者无法分辨走了哪条通道)。 | 3/hour(更严);可选反机器人钩子;全局待审上限,超限回同一通用 403 |
| `GET /web/claim` | **新**,服务端校验(非静态常量)。读 httpOnly claim cookie → 查令牌。有效未过期未用 → 返回 SETUP_PAGE 并注入 CSRF token(隐藏字段 + 非 httpOnly SameSite=strict cookie 双提交)。无效/缺失 → `303 → /`(像管理台一样"不存在",无 oracle)。不依赖 get_web_user。 | — |
| `POST /web/claim` | **新**,兑现+激活。Body `{username,password,csrf}`。CSRF:Origin/Referer + 双提交 compare_digest。校验 username `^[A-Za-z0-9_.-]{3,64}$`、password 8..128。**原子消耗**令牌(§2);同事务写用户名密码、提升状态(邀请→active/申请→pending_review)、建会话。唯一性靠 DB UNIQUE + 捕 IntegrityError。**任何**失败(令牌坏/过期/已用、用户名占用、邮箱占用、CSRF 失败)→ **唯一通用 `400 claim_invalid`**;可恢复的校验/唯一性失败**不消耗令牌**(可重试),只有成功才 flip used_at。成功回 `200 {redirect:'/account'}`。 | 10/hour/IP + 每令牌 ~5 次后自作废 |
| `POST {admin}/applications/{id}/approve` | pending→active(永久),application→approved,盖 reviewed_at/reviewer/note,解除 pending 网关限;幂等(稳定 idem_key=`approve:`+id 防重复充值)。 | 管理台 |
| `POST {admin}/applications/{id}/reject` | application→rejected,然后**硬删 User 行**(D2)。foreign_keys=ON → CASCADE 清 refresh/verification(claim)/authz/quota;applications.user_id 为 SET NULL → **申请行存活**为永久记录;AuditLog/Ledger 为 SET NULL 存活。删后该用户 lookup→None→401/403,新网关令牌铸不出(旧的在 pending TTL 内自然过期)。 | 管理台 |
| `GET {admin}/applications?status=pending` | **新**审核队列,最旧优先。返回 4 个申请文本 + 提交时长 + 关联用户快照(是否已设用户名、状态、余额、日用量)。前端一律 textContent 渲染。 | 管理台 |
| `GET {admin}/overview` | 扩展:加 pending_review + claiming 用户数、applications.pending 数、最旧待审时长(D2 不自动删 → 队列增长要可见)。 | 管理台 |
| 网关令牌签发(内部,非路由) | **加固**:签发前重读 User.status。claiming/disabled/缺失 → 拒;pending_review → 短 TTL(`pending_gateway_ttl_minutes` 默认 5)+ 起步配额。这是"用在审核前烧不动钱"的核心闸。 | — |

## 4. 库表改动(SQLite 友好)

- **users**:status 词表扩为 `claiming|active|pending_review|disabled`(列已存在,String(16));可选 CHECK 约束。无新列。
- **verification_tokens**:purpose 新增 `account_claim`;**加一列** `invite_code String(64) FK(invite_codes.code, SET NULL) nullable`(仅邀请通道令牌填,供退座);加 expires_at 索引(reaper 扫描便宜)。
- **applications(新表)**:`id pk / user_id FK(users.id, SET NULL, 可空——REJECT 硬删后申请行存活) / who_are_you / relationship_to_developer / how_did_you_hear / other(全 Text 可空) / status(pending|approved|rejected) / created_at / reviewed_at / reviewer / decision_note`;索引 status、created_at、user_id。
- **service_flags**:DEFAULT_FLAGS 加 `pending_intake_enabled: True`(独立于 registration_enabled 控申请入口)。
- **config.py**:`claim_ttl_minutes(15) / claim_cookie_name('vonish_claim') / public_origin / pending_starter_daily_limit / pending_gateway_ttl_minutes(5) / reaper_interval_seconds(900)`。

## 5. 暗门(隐藏管理指令)如何原样保住 —— 红线

1. 双模式是**纯前端切换**:邀请模式仍 POST `/web/register`(带 invite_code),申请模式 POST 新的 `/web/apply`(无任何 box 字段)。暗门只活在唯一有 invite_code 的端点里。
2. `web_register` 函数体逐字节不变(web.py:140–188):`box=invite_code.strip()` →(a)admin_command+admin_password →(b)bypass_command →(c)普通邀请。**指令匹配在 flag 检查之前、在任何邀请 DB 查询/令牌逻辑之前**——指令串绝不进 consume_invite,注册/登录关掉时管理员照样进得去。
3. 只有路径(c) 内部改了(建 claiming + 发令牌,替代原来的直接建号),在未动的分发下游,暗门不受影响。
4. bypass 指令仍是**直接**建 active + 建会话(不走两段式)——其终态会话 cookie 与"正常兑现完成"不可区分,错 bypass 串仍落到同一通用错误。⚠️ 这是对 D1 的**有意偏离**,需你点头。
5. 每个失败(错邀请/错指令/对指令错密码/bypass 唯一性冲突)出同一通用 `400 invite_invalid`;constant-time _matches + 空配置=禁用 保留;admin.login / admin.login.fail 审计保留。
6. 匹配指令不消耗邀请限流桶,错密码路径仍计数+审计。单测断言:invite 框里输 admin_command 回 `{redirect:admin_path}` 且从不碰 consume_invite/令牌表;随机邀请值与真 bypass 值在唯一性失败时回相同通用 400。

## 6. 安全属性(12 条,建成后须逐条守住)

枚举抵抗 ×3(register/claim/apply 各出唯一通用错) · 暗门保留 · constant-time 比较 · claim 令牌 race-safe 单次(rowcount==1)· 网关花费有界(pending 短 TTL+起步配额,绝不自动充值)· 三档限流 · CSRF 纵深(SameSite=strict + path 作用域 + Origin/Referer 白名单 + /web/claim 双提交)· reaper 防无界增长(退座在删除前)· REJECT 完整性(CASCADE 真触发,靠 foreign_keys=ON;申请行/审计/账本 SET NULL 存活)· cookie 卫生(claim cookie 专用助手,成败都删)。

## 7. 待你拍板的开放项(建设阶段前)

1. **申请通道反机器人**:D2(先用后审+不自动删)= 每个 bot 提交都是一个真账号要人工拒。限流+intake flag+全局待审上限能钝化,但**是否上 CAPTCHA/工作量证明**(在发令牌前)才是真防线 —— 需你定。
2. **拒绝后重申请**:硬删抹掉全部痕迹 → 被拒者可立刻重申再刷。若在意,可在存活的申请行上存**邮箱/IP 的哈希指纹**做节流(隐私权衡)—— 需你许可。
3. **网关是否会自查 status**:网关是独立的"只验签"组件。本 SPEC 用短 TTL+起步配额在签发侧兜底;若网关能加 status/黑名单校验更稳。需确认网关是否会因 pending_review 拦人。
4. **reaper 触发方式**:无外部调度器 → 拟"启动时 + 轻量间隔/铸造时顺扫";批量删避免长写锁。确认取哪种。
5. **admin_password 无 per-identity 退避**:仅 IP 桶+审计,建议对反复 admin.login.fail 加告警/软锁(阈值待定)。
6. **bypass 保持直连不走两段式**(§5.4):对 D1 的有意偏离,需你确认。
7. **用户名/邮箱采集时机**:本 SPEC 放在设定页(Stage 2,契合 User 模型注释与 D3)并用单一 claim_invalid+限流+失败不消耗令牌 中和枚举。若你更想在 Stage 1(邀请/申请限流下)采集,设定页就只设密码——可行但前端改动更大。

## 8. 有序实现清单(建设阶段)

1. config.py + flags.py 加配置/flag
2. models.py:VerificationToken 加 invite_code 列 + 索引;新增 Applications 表;User.status 注释/CHECK
3. tokens.py:issue_claim_token / consume_claim_token(守卫 UPDATE)/ status-aware 网关签发
4. service.py:register_invite_claim / submit_application / activate_claim(唯一性靠 UNIQUE+IntegrityError)
5. web.py:仅重接 register 路径(c);加 _set/_clear_claim_cookie(专用);加 /web/apply、GET+POST /web/claim;放宽 get_web_user 白名单;加 Origin/Referer CSRF 依赖
6. deps.py + service.py:放宽 get_current_user / authenticate 到白名单;require_admin 加 active 断言
7. 网关令牌加固(status-aware issuer + pending TTL/配额)
8. admin.py:applications 列表 + approve/reject(硬删靠 cascade,保申请行)+ overview 计数 + 审计
9. pages.py:register 面板扩双模式(申请模式无 box);SETUP_PAGE(带 CSRF);ACCOUNT_PAGE pending 横幅 + /web/session 返 status;ADMIN_PAGE 审核队列(textContent)
10. reaper.py:幂等扫(删过期令牌+authz code;删无活令牌的 claiming 用户,删前退座;批量)接入 main.lifespan
11. 测试:暗门/通用错/claim 各失败同错/apply 拒 invite_code 字段/pending 可登 disabled+claiming 不可/并发 claim 仅一个成功/弃单回收+退座/reject 硬删但申请行存活

## 9. 页面需求(交给 Claude Design 做视觉)

见同目录 `../login-page/BRIEF.md` 的「注册流程页面」增补段。核心:
- **注册面板 → 双模式**:邀请模式(保留 invite_code 为首字段,外观仍是普通邀请框,零暗示)/ 申请模式(4 个自由文本 + 模式切换);两模式失败显示**相同**通用错误。
- **设定页 SETUP_PAGE**:极简卡,用户名 + 密码两输入 + 提交;服务端在 cookie 有效时才渲染,携带 CSRF token。
- **pending 横幅**:account 页 status==pending_review 时静态 textContent 横幅「你的账号正在审核中,可正常使用;管理员通过后转为正式账号」。
- **管理台审核队列**:列 4 字段(textContent)+ 时长 + 用户快照 + 批准/拒绝按钮;overview 加待审 tile。
- **响应体奇偶一致**:register(邀请)与 apply(申请)成功体逐字节相同,页面与 cookie 一致,观察者不可辨通道(D1)。
