# VonishAgent 账号系统 + 上云 — 状态存档 (2026-07-04 更新)

> P0 管理台 + P1–P4 部署已完成并现场验证。剩余项全部卡在 owner 的两个动作上。
> 权威详细版：`C:\Users\19808\.claude\projects\F--39-105-132-24\memory\project-vonishagent-deploy.md`
> 服务器上的部署记录：`/home/admin/vonish-DEPLOYED.md`

## 已完成（本地验收 + 服务器现场验证双重通过）

1. **P0 管理台**（2026-07-04）：flags.py / admin.py(15端点) / ADMIN_PAGE(六tab) /
   web.py 密令分派（admin/bypass/generic 三态，compare_digest，审计）/ api+web 开关强制 /
   /service-status / 网关 fail-open 停服开关。验收：account 48/48 + gateway 5/5
   （`account-service/tests/acceptance_admin.py`、`gateway/tests/acceptance_service_gate.py`）。
2. **P1–P4 部署到小窝 (39.105.132.24)**：uv 装 cpython-3.11.15；
   systemd `vonish-account`(→127.0.0.1:8070) + `vonish-gateway`(→127.0.0.1:8080 仅回环)，开机自启；
   nginx `conf.d/vonish-account.conf` listen **34443 ssl**（自签证书）→8070；
   Redis：账号限流 DB2、网关计量 DB3；两份 .env chmod 600；SECRET_KEY 强随机、账号/网关已统一。
   **9/9 真实 TLS 冒烟全过**。数据库已擦回纯净（users=0，flags 自动播种=4）。
3. **P5 代码侧**：app `core/config.py` +`ACCOUNT_TLS_VERIFY`、`api/account.py` `_client()`
   helper（4 处 httpx 走 TLS 开关）。默认 verify=true，行为未变。

## 剩余（全部等 owner 两个动作）

1. **阿里云安全组放行 34443/tcp** → 之后：
   - 外网验证：`curl -k https://39.105.132.24:34443/health`
   - 翻本地 app `project/backend/.env`（**放行前勿翻，会断本地登录**）：
     `SECRET_KEY=<服务器同值>`、`ACCOUNT_SERVICE_BASE=https://39.105.132.24:34443`、
     `ACCOUNT_WEBSITE_URL=https://39.105.132.24:34443/`、`ACCOUNT_TLS_VERIFY=false`，重启 app
   - 官网注册页用 bypass 密令建首个真账号 / 用管理员密令进 `/admin` 全链路验收
2. **DeepSeek、Kimi API key** → 填进服务器 `/home/admin/vonish-gateway/.env` 后
   `systemctl restart vonish-gateway`（GLM 已可用）。

## 密令与密钥

三条密令（管理员密令/管理员密码/免验证注册密令）已由我生成，存于服务器
`/home/admin/account-service/.env`（ACCOUNT_ADMIN_COMMAND / ADMIN_PASSWORD / BYPASS_COMMAND），
并已在会话中交给 owner。SECRET_KEY 在两服务 .env 内（值相同）。
**本文件不含任何密钥明文（会进 git）。**

## 运维速查

```bash
systemctl status vonish-account vonish-gateway     # 状态
journalctl -u vonish-account -n 50                 # 日志
systemctl restart vonish-account vonish-gateway    # 重启
# 冒烟（服务器本机）：curl -sk https://127.0.0.1:34443/health
```
