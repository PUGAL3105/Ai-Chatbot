# Production Deployment & TLS Guide

## 1. Recommended TLS Architecture

The production stack uses **Caddy 2 (`caddy/Caddyfile` + `docker-compose.tls.yml`)** in front of the `frontend` Nginx container on `edge_net`:

- Terminates HTTPS (`:443`) with automatic Let's Encrypt ACME certificates for `PUBLIC_DOMAIN`.
- Automatically redirects all HTTP (`:80`) traffic to HTTPS (`:443`).
- Emits `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy` headers at the edge and forwards `X-Forwarded-Proto: https`.
- Preserves SSE streaming (`frontend/nginx.conf` already disables proxy buffering for `/api/`).
- Keeps `postgres` and `redis` isolated on the internal `backend_net` (`docker-compose.prod.yml`).

## 2. Required Production Environment Variables

Configure via a secret manager or host environment (never commit real `.env` files):

| Variable | Requirement |
|---|---|
| `APP_ENV` | `production` |
| `PUBLIC_DOMAIN` | Production hostname without scheme (e.g. `chat.example.org`) |
| `CORS_ORIGINS` | Explicit `https://` origin(s), no wildcards or `localhost` |
| `JWT_SECRET_KEY` | Cryptographically random secret, at least 32 characters |
| `GEMINI_API_KEY` | Backend-only Gemini API key |
| `DATABASE_URL` / `SYNC_DATABASE_URL` | TLS-enabled PostgreSQL + pgvector connection strings |
| `REDIS_URL` | TLS-enabled Redis (`rediss://...`) connection string |

## 3. Manual Production Deployment Steps (When Approved)

1. Point DNS `A`/`AAAA` record for `PUBLIC_DOMAIN` to the production host and open ports `80` and `443`.
2. Provision secrets into `backend/.env` (or host secret manager) from `backend/.env.production.example`.
3. Validate Compose configuration:
   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.tls.yml config --quiet
   ```
4. Start the production stack:
   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.tls.yml up -d --build
   ```
5. Verify `/health/ready` and HTTPS response headers over `https://$PUBLIC_DOMAIN`.

## 4. Rollback Reference

- Stable verified baseline commit: `6d48f29`
- Database rollback: `alembic downgrade -1` (after taking a backup with `scripts/backup_postgres.ps1`).
