# Vonish AI Gateway

A tiny **OpenAI-compatible key-broker proxy**. Clients (the desktop app and the
cloud app) authenticate with a short-lived **Vonish gateway token** and never hold
provider API keys. The gateway validates the token, routes to the right upstream
(DeepSeek / Kimi / GLM) with the **real key — held only here**, and streams the SSE
straight back.

It runs **no user code**, so even if the agent backend is compromised via
IPython/shell, the paid provider keys are not in that process.

```
 desktop / cloud app ──(Bearer gateway_token)──▶ vonish-gateway ──(Bearer sk-…)──▶ DeepSeek/Kimi/GLM
      only a token                                 keys live here                    real providers
```

## How it fits VonishAgent

The app's `official` AI-service mode issues a gateway token (JWT, `aud=vonish-gateway`,
signed with the app's `SECRET_KEY`) and points the model adapter at
`OFFICIAL_GATEWAY_BASE`. To make Official mode actually work, wire the two together:

1. Run this gateway (e.g. on `127.0.0.1:8080`).
2. In the app's `.env`:
   - `OFFICIAL_GATEWAY_BASE=http://127.0.0.1:8080/v1`
   - `OFFICIAL_GATEWAY_ENABLED=true`
3. Set `VONISH_GATEWAY_JWT_SECRET` **equal to the app's `SECRET_KEY`** (shared secret).

The app adapter already POSTs OpenAI-style to `{base}/chat/completions` with the
token as the bearer — so no adapter change is needed; only the base + key differ.

## Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/health` | none | liveness + which providers are configured |
| GET | `/v1/models` | gateway token | models this gateway serves |
| GET | `/v1/status` | gateway token | mock quota/usage (`limits_mocked: true`) |
| GET | `/v1/balance` | gateway token | per-provider account balance (DeepSeek / Kimi) |
| POST | `/v1/chat/completions` | gateway token | OpenAI-compatible chat, streaming passthrough |

### `GET /v1/balance`

Authenticates with the gateway token exactly like the chat route, then fetches each
provider's account balance **server-side** using the real provider key (the key is
never returned). Only providers with a documented simple balance API and a configured
key are queried — currently **DeepSeek** and **Kimi**; GLM has no such endpoint and is
omitted. Per-provider failures are isolated (one provider being down does not fail the
whole route). Response shape:

```json
{
  "balances": {
    "deepseek": { "is_available": true, "balance_infos": [ { "currency": "CNY", "total_balance": "…" } ] },
    "kimi":     { "code": 0, "data": { "available_balance": …, "voucher_balance": …, "cash_balance": … }, "status": "…" }
  }
}
```

A provider that is unconfigured or unreachable yields `{"error": "…"}` in its slot.

## Run

```bash
cd gateway
python -m pip install -r requirements.txt
cp .env.example .env          # fill in the provider keys + JWT secret
python app.py                 # or: uvicorn app:app --host 127.0.0.1 --port 8080
```

### systemd (server)

```ini
[Unit]
Description=Vonish AI Gateway
After=network-online.target

[Service]
User=admin
WorkingDirectory=/opt/vonish/gateway
EnvironmentFile=/opt/vonish/gateway/.env
ExecStart=/opt/vonish/gateway/.venv/bin/python app.py
Restart=on-failure
MemoryMax=256M

[Install]
WantedBy=multi-user.target
```

## 调试 (MoonPalace)

[MoonPalace](https://github.com/MoonshotAI/moonpalace) 是 Moonshot (Kimi) 官方的本地调试代理，
用来抓取并回放发往 Kimi 的完整请求/响应（包括最终未落盘的 SSE），方便排查 4xx 与流式问题。

```bash
# 安装
go install github.com/MoonshotAI/moonpalace@latest

# 启动本地代理
moonpalace start --port 9988
```

把某个客户端的 `base_url` 指向 `http://127.0.0.1:9988/v1`（例如临时把 `KIMI_API_BASE`
指过去，或直接让一个测试客户端走它），发起请求后即可离线检查：

```bash
moonpalace list                 # 列出最近抓到的请求
moonpalace inspect --id N       # 查看第 N 条的完整请求头/体与响应
```

排查完记得把 base_url 改回真实上游。MoonPalace 只对 Moonshot/Kimi 兼容协议有意义；
DeepSeek / GLM 的问题用各自的官方调试手段。

## Status / limitations (skeleton)

- **Metering is mock + in-memory** (`limits_mocked: true`). A real deploy backs
  quota/rate/cost with Redis (already on the server) or a DB. Streaming responses
  are counted as one request; token metering is exact only for non-streaming calls.
- Rate limiting and per-user model allowlists are not enforced yet — add before
  opening to untrusted users.
- Keys are never logged or returned; only metadata (user, provider, model) is logged.
