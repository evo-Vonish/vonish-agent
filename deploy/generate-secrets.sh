#!/usr/bin/env bash
# Generate the AI gateway environment. Account credentials are owned by the
# external OIDC provider and are intentionally absent from this repository.
set -euo pipefail

GW_ENV="gateway/.env"
if [ -e "$GW_ENV" ]; then
  echo "$GW_ENV already exists; refusing to overwrite it."
  exit 1
fi

mkdir -p gateway
umask 077
GATEWAY_SECRET="$(openssl rand -hex 32)"

cat > "$GW_ENV" <<EOF
VONISH_GATEWAY_JWT_SECRET=$GATEWAY_SECRET
VONISH_GATEWAY_JWT_ALG=HS256
VONISH_GATEWAY_AUD=vonish-gateway
VONISH_GATEWAY_REQUIRE_AUD=true
VONISH_GATEWAY_HOST=0.0.0.0
VONISH_GATEWAY_PORT=8080
VONISH_GATEWAY_REDIS_URL=redis://redis:6379/1

DEEPSEEK_API_KEY=${DEEPSEEK_API_KEY:-REPLACE_ME_DEEPSEEK}
DEEPSEEK_API_BASE=https://api.deepseek.com
KIMI_API_KEY=${KIMI_API_KEY:-REPLACE_ME_KIMI}
KIMI_API_BASE=https://api.moonshot.cn/v1
GLM_API_KEY=${GLM_API_KEY:-REPLACE_ME_GLM}
GLM_API_BASE=https://open.bigmodel.cn/api/paas/v4
EOF

chmod 600 "$GW_ENV"
echo "Wrote $GW_ENV. The app backend must use the same VONISH_GATEWAY_JWT_SECRET."
