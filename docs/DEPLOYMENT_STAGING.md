# Staging & Production Deployment Strategy

## 1. Hosting Comparison (Staging & Production)

| Option | Est. Monthly Cost (Staging / Small Prod) | PostgreSQL 16 + `pgvector` | Redis 7 + TLS | Persistent Storage & FastEmbed Cache | TLS & Scaling | Monitoring & Backups | Ops Complexity |
|---|---|---|---|---|---|---|---|
| **Single-VM Docker Compose (Hetzner CPX21 / DigitalOcean 4GB + Caddy/Nginx TLS)** | ~\$10–\$24/mo | Self-hosted `pgvector/pgvector:pg16` on attached SSD volume | Self-hosted `redis:7-alpine` on internal Docker network | Local SSD volumes (`pgdata`, `fastembed_cache`) | Automatic Let's Encrypt TLS via Caddy/Nginx; vertical scale | Prometheus `/api/v1/metrics` + `backup_postgres.ps1`/`pg_dump` to S3 | Low–Medium |
| **Managed PaaS (Render / Railway + Managed Postgres + Managed Redis)** | ~\$35–\$65/mo | Managed Postgres with `pgvector` extension | Managed Redis (TLS included) | Persistent disk mount for `fastembed_cache` | Built-in managed TLS + horizontal replicas | Built-in dashboards + automated daily PG snapshots | Low |
| **Cloud Containers (AWS ECS Fargate / GCP Cloud Run + RDS Postgres + ElastiCache/Memorystore)** | ~\$80–\$160+/mo | Managed RDS / Cloud SQL Postgres 16 (`pgvector`) | Managed ElastiCache / Memorystore (TLS + IAM/VPC) | EFS / Filestore or baked image cache | ALB / Cloud Load Balancer TLS + autoscaling | CloudWatch / Cloud Monitoring + automated PITR backups | High |

**Recommended Low-Cost Staging Option (Pending Approval):** Single-VM Docker Compose with [docker-compose.staging.yml](file:///c:/chatbot/docker-compose.staging.yml) behind a TLS-terminating reverse proxy (Nginx/Caddy), migrating to Managed Postgres + Managed Redis if multi-worker horizontal scaling is required.

## 2. Environment Separation

| Environment | `APP_ENV` | Secrets Source | Database / Redis | Docs Endpoint (`/docs`) |
|---|---|---|---|---|
| Local Dev | `development` | `backend/.env` (gitignored) | Docker Compose (`postgres`, `redis`) | Enabled |
| CI / Test | `test` | Ephemeral test env vars | In-memory SQLite + Fake/Mocked AI | Enabled |
| Staging | `staging` | Host secret manager / injected env | Managed PostgreSQL 16 (`pgvector`) + Redis 7 | Enabled (internal VPC) |
| Production | `production` | Cloud Secret Manager / KMS | Managed PostgreSQL 16 (`pgvector`) + Redis 7 (TLS) | Disabled (`docs_url=None`) |

## 2. Pre-Deployment Checklist

1. **Secrets:** Generate unique `JWT_SECRET_KEY` (>= 32 bytes), `POSTGRES_PASSWORD`, and `GEMINI_API_KEY` in the target secret manager. Never reuse dev secrets.
2. **CORS & HTTPS:** Set `CORS_ORIGINS` strictly to the staging/production HTTPS origin (e.g. `https://chat.staging.example.com`). Terminate TLS 1.2+ at the reverse proxy / load balancer (Nginx, ALB, or CloudFront) and forward `X-Forwarded-For` / `X-Request-ID`.
3. **SSE Reverse Proxy:** Ensure upstream proxy disables response buffering (`proxy_buffering off; proxy_cache off;`) and sets `proxy_read_timeout 120s` (already configured in `frontend/nginx.conf`).
4. **Rate Limiting Architecture:**
   - Single backend worker: `SlidingWindowRateLimiter` in-memory fallback preserves availability during brief Redis restarts.
   - Multi-worker / horizontal scaling (`workers > 1`): **Require** healthy Redis (`REDIS_URL` with TLS/auth) and alert on `health/ready` returning `"redis": "degraded"`, because in-memory fallback is per-process and does not share counters across workers.
5. **Observability:** Scrape `GET /api/v1/metrics?format=prometheus` (admin-authenticated) and monitor `/health/ready` (`database`, `redis`, `ai_provider_configured`). Logs are emitted as structured JSON with secret/URI redaction enabled.

## 3. Staging Rollout & Rollback Procedure

### Rollout
1. Take a pre-deploy `pg_dump` backup (`./scripts/backup_postgres.ps1`).
2. Pull/build tagged images (`docker compose -f docker-compose.yml -f docker-compose.prod.yml build`).
3. Run database migrations (`docker compose ... run --rm backend alembic upgrade head`).
4. Start services (`docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d`).
5. Verify `GET /health/ready` returns `200` with `"status": "ready"`.

### Rollback
1. Stop updated `backend` and `frontend` containers.
2. If schema migration was applied and is incompatible, run `alembic downgrade -1` (or restore pre-deploy `pg_dump` snapshot).
3. Re-deploy the previous known-good image tag and verify `/health/ready`.
