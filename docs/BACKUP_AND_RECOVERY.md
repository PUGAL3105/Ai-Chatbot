# Backup & Disaster Recovery Guide

## 1. Recovery Objectives

| Metric | Target | Notes |
|---|---|---|
| **RPO (Recovery Point Objective)** | **24 hours** (daily 02:00 UTC/local backup) | Can be reduced to **< 15 minutes** if managed PostgreSQL PITR / WAL archiving is enabled in production. |
| **RTO (Recovery Time Objective)** | **< 15 minutes** | Single-command `pg_restore` into target PostgreSQL 16 + `pgvector` instance. |

## 2. What Must Be Backed Up

| Asset | Storage | Backup Method | Criticality |
|---|---|---|---|
| Relational data, Alembic state & 384-dim `pgvector` embeddings | PostgreSQL 16 (`pgdata`) | `pg_dump -Fc` (schema, rows, `vector` extension, HNSW indexes) | Critical |
| Uploaded source documents | `documents` & `document_chunks` in PostgreSQL | Covered by `pg_dump` | Critical |
| FastEmbed model cache (`BAAI/bge-small-en-v1.5`) | `fastembed_cache` volume | Re-downloadable on startup | Low |
| Rate-limit & session memory | Redis (`redisdata`) | Ephemeral TTL (`<= 1800s`); no cold backup required | Low |
| Secrets (`backend/.env`) | Host / Secret Manager | Encrypted vault / KMS outside Git | Critical |

## 3. Automated Scheduling & Encryption

### Daily Scheduled Backup
- **Windows Host:** Run `.\scripts\register_backup_task.ps1` (registers daily `02:00` task executing `backup_postgres.ps1 -Encrypt`).
- **Linux Host (cron):**
  ```cron
  0 2 * * * cd /opt/chatbot && pwsh -File ./scripts/backup_postgres.ps1 -OutputDir /var/backups/chatbot -KeepDays 14 -Encrypt -UploadOffHost
  ```

### Encryption & Off-Host Object Storage
- **Encryption before off-host transfer:** Pass `-Encrypt` with `BACKUP_ENCRYPTION_KEY` (stored in host secret manager, min 16 chars). `backup_postgres.ps1` derives separate 256-bit encryption and MAC keys via PBKDF2-HMAC-SHA256 (`100,000` iterations) and writes **AES-256-CBC + HMAC-SHA256** `.dump.enc` files plus `.sha256` checksums. Plaintext `.dump` files and container `/tmp/chatbot_backup_*.dump` artifacts are always removed in `finally {}` on both success and failure.
- **Off-host S3-compatible storage:** Pass `-UploadOffHost` with `BACKUP_S3_URI` (`s3://bucket/prefix`), optional `BACKUP_S3_ENDPOINT_URL` (HTTPS required for all non-local endpoints), and standard AWS/IAM credentials (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` or instance role — never hardcoded). Every upload is verified immediately via `aws s3api head-object` against the local file's exact `ContentLength`.
- **Concurrent execution protection:** A PID lockfile (`.backup.lock`) prevents overlapping backup runs while automatically recovering stale locks from dead processes.
- **Retention & Alerting:** Pruning runs only after full backup success and always preserves at least the **2 newest** valid backups regardless of `KeepDays` (`14` days default); set `BACKUP_ALERT_WEBHOOK_URL` to receive failure notifications. Logs are written to `backups/backup.log`.

## 4. Isolated Restoration & Verification Procedure

**Never restore directly over an active development or production database.** Always verify into an isolated database first using `scripts/verify_restore.ps1`:

```powershell
# Verify an encrypted (or plain .dump) backup into an isolated database and clean up automatically:
.\scripts\verify_restore.ps1 -BackupFile .\backups\chatbot_pgvector_YYYYMMDD_HHMMSS.dump.enc
```

`verify_restore.ps1` validates HMAC-SHA256 before decrypting, restores into `chatbot_restore_verify`, asserts `alembic_version` (`0002_agentic_road_rescue`), `pgvector`, HNSW index count (`pg_indexes`), sequences (`pg_sequences`), and Road Rescue table counts, and cleans up all temporary files and databases in `finally {}`.

Manual disaster recovery steps into a fresh PostgreSQL instance:
1. Decrypt `.dump.enc` (if encrypted) using `BACKUP_ENCRYPTION_KEY`.
2. Create the target database with `pgvector` support and run `pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-acl <dump_file>`.
3. Verify `alembic current` matches `0002_agentic_road_rescue` and check row counts in `users`, `vehicles`, `service_providers`, `roadside_bookings`, `agent_execution_records`, `documents`, and `document_chunks`.
4. Start the backend (`docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.tls.yml up -d`) and verify `/health/ready`.
