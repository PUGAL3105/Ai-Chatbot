# Backup & Disaster Recovery Guide

## 1. What Must Be Backed Up

| Asset | Storage | Backup Method | Criticality |
|---|---|---|---|
| Relational data & 384-dim `pgvector` embeddings | PostgreSQL 16 (`pgdata` volume) | `pg_dump -Fc` (includes schema, rows, `vector` extension, HNSW indexes) | Critical |
| FastEmbed model cache (`BAAI/bge-small-en-v1.5`) | `fastembed_cache` volume | Re-downloadable on startup; cache backup optional | Low |
| Uploaded source documents | Extracted & stored as `documents` + `document_chunks` in PostgreSQL | Covered by `pg_dump` | Critical |
| Rate-limit counters | Redis (`redisdata` volume) | Ephemeral sliding window (TTL <= 60s); no cold-backup needed | Low |
| Secrets (`backend/.env`) | Host / Secret Manager | Encrypted vault / KMS outside git | Critical |

## 2. Backup Procedure

Run the automated script from the repository root:

```powershell
.\scripts\backup_postgres.ps1 -OutputDir .\backups -KeepDays 14
```

Manual equivalent:

```powershell
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > .\backups\chatbot_pgvector_manual.dump
```

## 3. Retention & Security

- **Retention:** Keep daily backups for 14 days (`-KeepDays 14`) and weekly snapshots for 90 days in off-host encrypted storage (e.g., S3/GCS with SSE-KMS).
- **Security:** Backup files contain user emails, password hashes, conversation history, and internal document chunks. Restrict directory permissions, encrypt at rest before off-site transfer, and never commit `backups/` or `.dump` files to Git.

## 4. Isolated Restoration & Verification Procedure

**Never restore directly over a live production database.** Always test restoration into an isolated database first:

```powershell
# 1. Create an isolated target database
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE chatbot_restore_test;"'

# 2. Restore the custom-format dump into the isolated database
cmd /c 'docker compose exec -T postgres sh -c "pg_restore -U \"$POSTGRES_USER\" -d chatbot_restore_test --no-owner --no-acl" < .\backups\chatbot_pgvector_YYYYMMDD_HHMMSS.dump'

# 3. Verify pgvector extension, HNSW index, and row counts
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d chatbot_restore_test -c "\dx vector"'
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d chatbot_restore_test -c "SELECT count(*) AS docs FROM documents; SELECT count(*) AS chunks FROM document_chunks;"'

# 4. Clean up the isolated test database
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE chatbot_restore_test;"'
```
