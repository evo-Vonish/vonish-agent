# v2026.8.8 Tokyo deployment

This is the production runbook for the xiaowo server named `tokyo`. VonishAgent
does not ship a local account service or password database. Registration, login,
MFA, recovery, and suspension are delegated to external OIDC; Tokyo currently
uses ZITADEL. The application retains `/api/account/*` as its provider-neutral
interface and stores provider tokens only in its HttpOnly BFF session.

## Production topology

Tokyo deliberately uses two independent Compose projects:

| Project | Working directory | Services | Host exposure |
|---|---|---|---|
| `vonish` | `/opt/vonish` | Gateway + Redis metering | Gateway on `127.0.0.1:8080` |
| `vonishapp` | `/opt/vonish/app` | App backend + PostgreSQL | Backend on `127.0.0.1:8090`; PostgreSQL internal only |

The application joins the platform network `vonish_vonish` as an external
network. Caddy serves the SPA from `/var/www/vonish-app`, proxies `/api/*` to
port 8090 with SSE buffering disabled, and rewrites the existing Tokyo
`/auth/callback` registration to `/api/account/callback`. The ZITADEL deployment
is an external identity-provider stack and is not the deleted application-local
account service.

Release bundles use `/opt/vonish/releases/<release-id>/` and contain separate
`backend`, `frontend-dist`, `gateway`, `app-deploy`, and `platform-deploy`
artifacts. Never place production `.env` files inside a release bundle.

## Secret and identity boundary

The application environment must include:

- `AUTH_REQUIRED=true`
- `IS_CLOUD=true`
- `ALLOW_CLOUD_FULL_ACCESS=false`
- `CLOUD_WORKSPACE_ISOLATION=true`
- `ACCOUNT_OIDC_ISSUER`
- `ACCOUNT_OIDC_CLIENT_ID`
- `ACCOUNT_OIDC_AUDIENCE`
- `ACCOUNT_OIDC_REDIRECT_URI`
- `ACCOUNT_OIDC_API_CLIENT_ID`
- `ACCOUNT_OIDC_API_CLIENT_SECRET`
- optional `ACCOUNT_OIDC_SCOPES` and `ACCOUNT_OIDC_AUDIENCE_SCOPE`

New OIDC applications should register the public
`https://<app-origin>/api/account/callback` URL. Tokyo may keep its existing
`/auth/callback` registration because Caddy performs the compatibility rewrite.

`VONISH_GATEWAY_JWT_SECRET` must match between `/opt/vonish/gateway/.env` and
`/opt/vonish/app/app.env`; the application's `SECRET_KEY` is a separate secret.
Provider API keys live only in the Gateway environment.

The generators are **first-boot only**:

- `deploy/generate-secrets.sh` creates `gateway/.env` and refuses to overwrite it.
- `project/deploy/gen-app-env.sh` creates `/opt/vonish/app/app.env`, requires the
  OIDC values above, imports the existing Gateway signing secret, and refuses to
  overwrite the file.

For an upgrade, preserve the existing `/opt/vonish/gateway/.env` and
`/opt/vonish/app/app.env`. Do not rerun a generator, recreate secrets, copy an
example environment over production, or print secret values into a deployment
log.

## Pre-deployment backup

Run the backup before replacing any live directory. Use the same UTC release ID
as the staged release bundle:

```bash
release_id=20260808T190454Z
release_dir="/opt/vonish/releases/$release_id"
test -d "$release_dir"
chmod 0700 "$release_dir"
test ! -e "$release_dir/predeploy"
install -d -m 0700 "$release_dir/predeploy"
test ! -e "/opt/vonish/app/backend.predeploy-$release_id"
test ! -e "/var/www/vonish-app.predeploy-$release_id"
test ! -e "/opt/vonish/gateway.predeploy-$release_id"
test ! -e "/opt/vonish/app/docker-compose.app.yml.predeploy-$release_id"
test ! -e "/opt/vonish/docker-compose.yml.predeploy-$release_id"

cp -a /opt/vonish/app/backend "/opt/vonish/app/backend.predeploy-$release_id"
cp -a /var/www/vonish-app "/var/www/vonish-app.predeploy-$release_id"
cp -a /opt/vonish/gateway "/opt/vonish/gateway.predeploy-$release_id"
cp -a /opt/vonish/app/docker-compose.app.yml "/opt/vonish/app/docker-compose.app.yml.predeploy-$release_id"
cp -a /opt/vonish/docker-compose.yml "/opt/vonish/docker-compose.yml.predeploy-$release_id"
install -m 0600 /opt/vonish/app/app.env "$release_dir/predeploy/app.env"
install -m 0600 /opt/vonish/gateway/.env "$release_dir/predeploy/gateway.env"
install -m 0600 /etc/caddy/Caddyfile "$release_dir/predeploy/Caddyfile"

cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml exec -T postgres \
  sh -lc 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > "$release_dir/predeploy/postgres.dump"

tar -C /opt/vonish/data -czf "$release_dir/predeploy/app-data.tgz" \
  app-workspaces app-cache
```

The PostgreSQL dump and workspace archive are part of the rollback boundary;
copying only backend code is not a complete backup. Keep the release directory
mode restricted because its `predeploy` directory contains secrets.

### Daily recovery backups

Install the versioned backup job once on each production host. It keeps daily
backups separate from release rollback bundles, writes into a temporary
directory, verifies every artifact, and only then publishes the timestamped
directory. The default retention is 14 days.

```bash
install -m 0750 deploy/vonish-backup.sh /usr/local/sbin/vonish-backup
install -m 0644 deploy/systemd/vonish-backup.service /etc/systemd/system/
install -m 0644 deploy/systemd/vonish-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now vonish-backup.timer
systemctl start vonish-backup.service
systemctl status vonish-backup.service --no-pager
systemctl list-timers vonish-backup.timer --no-pager
```

Backups are stored under `/opt/vonish/backups/daily/` and include the App and
ZITADEL databases, Gateway Redis snapshot, workspace/cache archive, MemoryCore
and Memory Hub volumes, Caddy/ZITADEL configuration, protected environment
files, Compose definitions, and a verified `SHA256SUMS` manifest. Never copy
this directory into a release bundle or expose it through the web server.
Regenerable ZITADEL login builds and historical installer archives are excluded;
the ZITADEL database and protected configuration remain in the backup.

## Install release artifacts

Replace live directories atomically where possible. The release bundle must not
contain `app.env` or `gateway/.env`; the commands below leave both live secret
files in place.

```bash
release_id=20260808T190454Z
release_dir="/opt/vonish/releases/$release_id"
test -d "$release_dir/backend"
test -d "$release_dir/frontend-dist"
test -d "$release_dir/gateway"
test ! -e "$release_dir/gateway/.env"
test ! -e "$release_dir/app-deploy/app.env"
test -d "/opt/vonish/app/backend.predeploy-$release_id"
test -d "/opt/vonish/gateway.predeploy-$release_id"
test ! -e "/opt/vonish/app/backend.replaced-$release_id"
test ! -e "/opt/vonish/gateway.replaced-$release_id"
test ! -e "/var/www/vonish-app.replaced-$release_id"

mv /opt/vonish/app/backend "/opt/vonish/app/backend.replaced-$release_id"
cp -a "$release_dir/backend" /opt/vonish/app/backend

mv /opt/vonish/gateway "/opt/vonish/gateway.replaced-$release_id"
cp -a "$release_dir/gateway" /opt/vonish/gateway
install -m 0600 "$release_dir/predeploy/gateway.env" /opt/vonish/gateway/.env

install -m 0644 "$release_dir/app-deploy/.dockerignore" /opt/vonish/app/.dockerignore
install -m 0644 "$release_dir/app-deploy/Dockerfile" /opt/vonish/app/Dockerfile
install -m 0644 "$release_dir/app-deploy/requirements.docker.txt" /opt/vonish/app/requirements.docker.txt
install -m 0644 "$release_dir/app-deploy/docker-compose.app.yml" /opt/vonish/app/docker-compose.app.yml
install -m 0644 "$release_dir/app-deploy/caddy-app.conf" /opt/vonish/app/caddy-app.conf
install -m 0755 "$release_dir/app-deploy/gen-app-env.sh" /opt/vonish/app/gen-app-env.sh
install -m 0644 "$release_dir/platform-deploy/docker-compose.yml" /opt/vonish/docker-compose.yml
install -m 0755 "$release_dir/platform-deploy/generate-secrets.sh" /opt/vonish/generate-secrets.sh

static_next="/var/www/vonish-app.next-$release_id"
test ! -e "$static_next"
install -d -m 0755 "$static_next"
cp -a "$release_dir/frontend-dist/." "$static_next/"
mv /var/www/vonish-app "/var/www/vonish-app.replaced-$release_id"
mv "$static_next" /var/www/vonish-app
```

## Start or update the stacks

Start the platform first so the shared network, Redis, and Gateway exist:

```bash
cd /opt/vonish
docker compose -p vonish -f docker-compose.yml config --quiet
docker compose -p vonish -f docker-compose.yml up -d --build
```

Then start the application. **Every application Compose command must include
`--env-file app.env`**, including `config`, `up`, `ps`, `logs`, `exec`, and
`down`. `env_file: ./app.env` inside the service is not sufficient because
Compose must interpolate `${APP_DB_*}` before it creates the containers.

```bash
cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml config --quiet
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml up -d --build
```

Finally validate and reload Caddy only if its configuration changed:

```bash
caddy validate --config /etc/caddy/Caddyfile
systemctl reload caddy
```

## Verification

```bash
cd /opt/vonish
docker compose -p vonish -f docker-compose.yml ps
curl -fsS http://127.0.0.1:8080/health

cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml ps
curl -fsS http://127.0.0.1:8090/health

curl -fsS https://app.vonish.dev/ >/dev/null
```

Do a browser smoke test as a real OIDC user: login, callback, page refresh,
token refresh, logout, and a second-user ownership check. Browser storage must
not contain an access or refresh token. Verify Kimi appears as `kimi-k3` (Kimi
K3 Max); legacy `kimi-k2-7` is read compatibility only.

The v2026.8.8 release baseline also records a successful frontend production
build, 295 backend tests, full Python compilation, and Gateway compilation.

## Rollback

Rollback code/static files first. Restore PostgreSQL or workspace data only when
the release changed their schema or contents and the data rollback is intended.

```bash
release_id=20260808T190454Z
rollback_id="$(date -u +%Y%m%dT%H%M%SZ)"
release_dir="/opt/vonish/releases/$release_id"
test -d "$release_dir/predeploy"

cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml down
mv backend "backend.failed-$rollback_id"
cp -a "backend.predeploy-$release_id" backend
cp -a "docker-compose.app.yml.predeploy-$release_id" docker-compose.app.yml

mv /var/www/vonish-app "/var/www/vonish-app.failed-$rollback_id"
cp -a "/var/www/vonish-app.predeploy-$release_id" /var/www/vonish-app

docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml up -d --build
```

If a database restore is required, keep `app-backend` stopped, start only
PostgreSQL, restore the dump, then start the whole application stack:

```bash
release_id=20260808T190454Z
release_dir="/opt/vonish/releases/$release_id"
cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml down
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml up -d postgres
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml exec -T postgres \
  sh -lc 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < "$release_dir/predeploy/postgres.dump"
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml up -d --build
```

Restore `app.env` only if an environment change caused the failure; otherwise
keep the current secret file. When restoration is required, use
`install -m 0600 "$release_dir/predeploy/app.env" /opt/vonish/app/app.env`.
Restore `app-data.tgz` only after moving the current workspace/cache directories
aside so the operation remains recoverable:

```bash
release_id=20260808T190454Z
release_dir="/opt/vonish/releases/$release_id"
rollback_id="$(date -u +%Y%m%dT%H%M%SZ)"
mv /opt/vonish/data/app-workspaces "/opt/vonish/data/app-workspaces.failed-$rollback_id"
mv /opt/vonish/data/app-cache "/opt/vonish/data/app-cache.failed-$rollback_id"
tar -C /opt/vonish/data -xzf "$release_dir/predeploy/app-data.tgz"
```

For a Gateway/platform rollback, stop `vonishapp` first, then restore
`/opt/vonish/gateway.predeploy-<release-id>` and
`/opt/vonish/docker-compose.yml.predeploy-<release-id>`:

```bash
release_id=20260808T190454Z
rollback_id="$(date -u +%Y%m%dT%H%M%SZ)"

cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml down

cd /opt/vonish
docker compose -p vonish -f docker-compose.yml down
mv gateway "gateway.failed-$rollback_id"
cp -a "gateway.predeploy-$release_id" gateway
cp -a "docker-compose.yml.predeploy-$release_id" docker-compose.yml
docker compose -p vonish -f docker-compose.yml up -d --build

cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml up -d --build
```

Repeat all Compose, loopback, public-page, and OIDC smoke checks after any
rollback. Keep the `.failed-*`, `.replaced-*`, and `.predeploy-*` copies until
the restored release has been verified.
