#!/usr/bin/env bash
# Generate ALL secrets for the Vonish account system on the server, ONCE.
# Writes account-service/.env + gateway/.env (chmod 600), prints the values you
# must record (the shared SECRET_KEY goes into the desktop app .env too).
#
# Run from /opt/vonish:   bash generate-secrets.sh
# Re-running OVERWRITES the .env files — it refuses if they already exist unless
# you pass --force (protects a live deployment's secrets, esp. the write-once pepper).
set -euo pipefail
cd "$(dirname "$0")"

FORCE=0; [ "${1:-}" = "--force" ] && FORCE=1
ACC_ENV=account-service/.env
GW_ENV=gateway/.env
if { [ -f "$ACC_ENV" ] || [ -f "$GW_ENV" ]; } && [ "$FORCE" -ne 1 ]; then
  echo "REFUSING: $ACC_ENV / $GW_ENV already exist. Re-run with --force to overwrite (this rotates SECRET_KEY + pepper = logs everyone out / breaks existing hashes)." >&2
  exit 1
fi

rnd()  { openssl rand -hex "${1:-24}"; }
b64()  { openssl rand -base64 "${1:-12}" | tr -d '=+/' | cut -c1-"${2:-16}"; }

# --- shared + account secrets (generated once) ---
SECRET_KEY="$(openssl rand -hex 32)"          # SAME value in account + gateway + app
PEPPER="$(rnd 16)"                            # WRITE-ONCE: HMAC'd into every password hash
ADMIN_CMD="vw-adm-$(b64 12 12)"               # secret command box: opens the admin console
ADMIN_PW="$(b64 18 20)"                       # >=8 chars (register-form min_length)
BYPASS_CMD="vw-byp-$(b64 12 12)"              # secret command box: register without invite
ADMIN_PATH="/admin-$(rnd 5)"                  # SALTED admin URL (安全性网页撒盐)

# --- provider keys for the gateway (owner fills the two blanks) ---
DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-REPLACE_ME_DEEPSEEK}"
KIMI_API_KEY="${KIMI_API_KEY:-REPLACE_ME_KIMI}"
GLM_API_KEY="${GLM_API_KEY:-95397ec3ce65489bb01afd352984ad43.iJey5Ak1GIiYZ9R6}"

umask 077

cat > "$ACC_ENV" <<EOF
# account-service — generated $(date -u +%FT%TZ). chmod 600. NEVER commit.
ACCOUNT_SECRET_KEY=${SECRET_KEY}
ACCOUNT_PASSWORD_PEPPER=${PEPPER}
ACCOUNT_ADMIN_COMMAND=${ADMIN_CMD}
ACCOUNT_ADMIN_PASSWORD=${ADMIN_PW}
ACCOUNT_BYPASS_COMMAND=${BYPASS_CMD}
ACCOUNT_ADMIN_PATH=${ADMIN_PATH}
ACCOUNT_COOKIE_SECURE=true
ACCOUNT_COOKIE_SAMESITE=lax
# host/port/db/redis/gateway-base come from docker-compose environment:
EOF

cat > "$GW_ENV" <<EOF
# gateway — generated $(date -u +%FT%TZ). chmod 600. NEVER commit.
VONISH_GATEWAY_JWT_SECRET=${SECRET_KEY}
VONISH_GATEWAY_AUD=vonish-gateway
VONISH_GATEWAY_REQUIRE_AUD=true
VONISH_GATEWAY_MODELS=deepseek-v4-pro,kimi-k2.7-code,glm-5.2
DEEPSEEK_API_KEY=${DEEPSEEK_API_KEY}
DEEPSEEK_API_BASE=https://api.deepseek.com
KIMI_API_KEY=${KIMI_API_KEY}
KIMI_API_BASE=https://api.moonshot.cn/v1
GLM_API_KEY=${GLM_API_KEY}
GLM_API_BASE=https://open.bigmodel.cn/api/paas/v4
# host/port/redis/account-base come from docker-compose environment:
EOF

chmod 600 "$ACC_ENV" "$GW_ENV"

cat <<EOF

================= RECORD THESE NOW (shown once) =================
SHARED SECRET_KEY (put in the DESKTOP APP .env as SECRET_KEY=, must be identical):
  ${SECRET_KEY}

ADMIN CONSOLE (enter on the register page's invite box):
  admin command  (ACCOUNT_ADMIN_COMMAND):  ${ADMIN_CMD}
  admin password (in the password field):  ${ADMIN_PW}
  bypass command (invite-free register):   ${BYPASS_CMD}
  SALTED admin URL:                        https://account.vonish.dev${ADMIN_PATH}

PEPPER (write-once — store it; a rebuild MUST reuse it): ${PEPPER}
================================================================
$( [ "$DEEPSEEK_API_KEY" = "REPLACE_ME_DEEPSEEK" ] && echo "!! DEEPSEEK_API_KEY still a placeholder — edit ${GW_ENV} before starting the gateway." )
$( [ "$KIMI_API_KEY" = "REPLACE_ME_KIMI" ] && echo "!! KIMI_API_KEY still a placeholder — edit ${GW_ENV} before starting the gateway." )
EOF
