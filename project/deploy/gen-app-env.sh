#!/usr/bin/env bash
# ============================================================================
# Generate /opt/vonish/app/app.env for the VonishAgent app-backend on Tokyo.
# Pulls the SHARED SECRET_KEY from the account stack so tokens interoperate.
# Idempotent-ish: refuses to clobber an existing app.env (keeps DB password stable).
# ============================================================================
set -euo pipefail

APP_DIR="/opt/vonish/app"
ENV_FILE="$APP_DIR/app.env"
ACCOUNT_ENV="/opt/vonish/account-service/.env"

mkdir -p "$APP_DIR"

if [ -f "$ENV_FILE" ]; then
    echo "app.env already exists — leaving it untouched (delete it manually to regenerate)."
    exit 0
fi

# Shared secret so account-service-signed tokens validate in the app (HS256).
SECRET_KEY="$(grep -E '^ACCOUNT_SECRET_KEY=' "$ACCOUNT_ENV" | head -1 | cut -d= -f2-)"
if [ -z "$SECRET_KEY" ]; then
    echo "FATAL: could not read ACCOUNT_SECRET_KEY from $ACCOUNT_ENV" >&2
    exit 1
fi

# Strong random Postgres credentials (hex, no shell-special chars, URL-safe).
DB_USER="vonishapp"
DB_NAME="vonishapp"
DB_PASSWORD="$(openssl rand -hex 24)"

cat > "$ENV_FILE" <<EOF
# ===== VonishAgent app-backend — Tokyo production env (generated) =====
# Postgres (compose service "postgres", internal network only)
APP_DB_NAME=$DB_NAME
APP_DB_USER=$DB_USER
APP_DB_PASSWORD=$DB_PASSWORD
DATABASE_URL=postgresql+asyncpg://$DB_USER:$DB_PASSWORD@postgres:5432/$DB_NAME

# ===== Auth / account authority (SHARED secret with account-service) =====
SECRET_KEY=$SECRET_KEY
AUTH_REQUIRED=true
AUTH_TOKEN_ALGORITHM=HS256
ACCOUNT_SERVICE_BASE=https://account.vonish.dev
ACCOUNT_WEBSITE_URL=https://account.vonish.dev/
ACCOUNT_TLS_VERIFY=true

# ===== Official AI gateway (internal, same compose network) =====
OFFICIAL_GATEWAY_ENABLED=true
OFFICIAL_GATEWAY_BASE=http://gateway:8080/v1
VONISH_GATEWAY_JWT_SECRET=$SECRET_KEY

# ===== Redis (reuse existing service, logical DB 3) =====
REDIS_URL=redis://redis:6379/3

# ===== Workspace (host bind mount for persistence) =====
WORKSPACE_ROOT=/data/workspaces
WORKSPACE_LOCAL_CACHE=/data/workspace_cache

# ===== Server =====
HOST=0.0.0.0
PORT=8090
RELOAD=false
LOG_LEVEL=INFO

# ===== Heavy tool runtimes DISABLED for v1 (this box can't run them) =====
# Node search runtime: node_modules are Windows-built; not rebuilt for Linux yet.
HOLLOW_SEARCH_CORE_ENABLED=false
HOLLOW_SEARCH_CORE_AUTO_START=false
# Playwright/Chromium/sharp: too heavy / not installed on this box.
BROWSER_RUNTIME_ENABLED=false
BROWSER_RUNTIME_AUTO_START=false
# scrapling render/stealth needs Chromium; keep only the HTTP tier available.
SCRAPLING_ENABLED=true
SCRAPLING_RENDER_BACKEND=scrapling

# ===== Cloud safety: never let the model escape the workspace =====
ALLOW_CLOUD_FULL_ACCESS=false
CLOUD_WORKSPACE_ISOLATION=true
EOF

chmod 600 "$ENV_FILE"
echo "Wrote $ENV_FILE"
echo "DB_PASSWORD first6: ${DB_PASSWORD:0:6}... (redacted)"
echo "SECRET_KEY first6:  ${SECRET_KEY:0:6}... (shared with account-service)"
