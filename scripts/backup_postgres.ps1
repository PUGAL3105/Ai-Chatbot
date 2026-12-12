<#
.SYNOPSIS
    Creates a compressed custom-format PostgreSQL + pgvector backup from the Docker Compose stack.
.DESCRIPTION
    Runs pg_dump -Fc against the running postgres container without exposing secrets or touching live data.
#>
param(
    [string]$OutputDir = "backups",
    [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir | Out-Null
}

$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupFile = Join-Path $OutputDir "chatbot_pgvector_$timestamp.dump"

Write-Host "Creating PostgreSQL + pgvector backup at $backupFile..."
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/chatbot_backup.dump'
if ($LASTEXITCODE -ne 0) {
    throw "pg_dump failed inside postgres container."
}
docker compose cp postgres:/tmp/chatbot_backup.dump $backupFile
docker compose exec -T postgres rm -f /tmp/chatbot_backup.dump
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $backupFile) -or (Get-Item $backupFile).Length -eq 0) {
    throw "Backup failed or produced an empty file."
}

# Enforce retention policy
$cutoff = (Get-Date).AddDays(-$KeepDays)
Get-ChildItem -Path $OutputDir -Filter "chatbot_pgvector_*.dump" |
    Where-Object { $_.LastWriteTime -lt $cutoff } |
    Remove-Item -Force

Write-Host "Backup completed successfully: $backupFile ($((Get-Item $backupFile).Length) bytes)"
