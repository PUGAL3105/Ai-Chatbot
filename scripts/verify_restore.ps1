<#
.SYNOPSIS
    Restores a PostgreSQL + pgvector backup into an isolated verification database and checks integrity.
.DESCRIPTION
    Supports plain .dump and AES-256-CBC+HMAC-SHA256 encrypted .dump.enc files (via BACKUP_ENCRYPTION_KEY).
    Never modifies the active chatbot database; creates and drops an isolated verification database.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$TestDb = "chatbot_restore_verify"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $BackupFile)) {
    throw "Backup file not found: $BackupFile"
}
if ($TestDb -eq "chatbot" -or $TestDb -eq "postgres") {
    throw "Refusing to restore over active database '$TestDb'."
}

function Unprotect-BackupFile {
    param([string]$EncPath, [string]$PlainPath, [string]$Passphrase)
    $all = [System.IO.File]::ReadAllBytes($EncPath)
    if ($all.Length -lt 64) {
        throw "Encrypted backup file is too small or corrupted."
    }
    $salt = $all[0..15]
    $iv = $all[16..31]
    $tagStart = $all.Length - 32
    $cipherLen = $tagStart - 32
    $cipherBytes = New-Object byte[] $cipherLen
    [Buffer]::BlockCopy($all, 32, $cipherBytes, 0, $cipherLen)
    $expectedTag = $all[$tagStart..($all.Length - 1)]

    $kdf = New-Object System.Security.Cryptography.Rfc2898DeriveBytes(
        $Passphrase, $salt, 100000, [System.Security.Cryptography.HashAlgorithmName]::SHA256
    )
    $keyBytes = $kdf.GetBytes(64)
    $encKey = $keyBytes[0..31]
    $macKey = $keyBytes[32..63]

    $payload = $all[0..($tagStart - 1)]
    $hmac = New-Object System.Security.Cryptography.HMACSHA256(,$macKey)
    $actualTag = $hmac.ComputeHash($payload)
    $diff = 0
    for ($i = 0; $i -lt 32; $i++) {
        $diff = $diff -bor ($expectedTag[$i] -bxor $actualTag[$i])
    }
    if ($diff -ne 0) {
        throw "HMAC verification failed — wrong BACKUP_ENCRYPTION_KEY or tampered backup."
    }

    $aes = [System.Security.Cryptography.Aes]::Create()
    $aes.KeySize = 256
    $aes.Mode = [System.Security.Cryptography.CipherMode]::CBC
    $aes.Padding = [System.Security.Cryptography.PaddingMode]::PKCS7
    $aes.Key = $encKey
    $aes.IV = $iv
    try {
        $decryptor = $aes.CreateDecryptor()
        $plainBytes = $decryptor.TransformFinalBlock($cipherBytes, 0, $cipherBytes.Length)
        [System.IO.File]::WriteAllBytes($PlainPath, $plainBytes)
    } finally {
        $aes.Dispose()
        $hmac.Dispose()
        $kdf.Dispose()
    }
}

$tempPlain = $null
$dumpToRestore = $BackupFile
if ($BackupFile.EndsWith(".enc")) {
    $encKey = $env:BACKUP_ENCRYPTION_KEY
    if (-not $encKey) {
        throw "BACKUP_ENCRYPTION_KEY must be set to decrypt $BackupFile."
    }
    $tempPlain = Join-Path ([System.IO.Path]::GetTempPath()) ("chatbot_restore_" + [Guid]::NewGuid().ToString("N") + ".dump")
    Unprotect-BackupFile -EncPath $BackupFile -PlainPath $tempPlain -Passphrase $encKey
    $dumpToRestore = $tempPlain
}

if ($TestDb -notmatch "^[a-zA-Z0-9_]+$") {
    throw "Invalid TestDb identifier '$TestDb'."
}

try {
    "DROP DATABASE IF EXISTS $TestDb;" | docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres'
    "CREATE DATABASE $TestDb;" | docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres'

    docker compose cp $dumpToRestore postgres:/tmp/verify_restore.dump
    docker compose exec -T postgres sh -c "pg_restore -U `"`$POSTGRES_USER`" -d $TestDb --no-owner --no-acl /tmp/verify_restore.dump"
    if ($LASTEXITCODE -ne 0) {
        throw "pg_restore into isolated database '$TestDb' failed."
    }

    $verifySql = @"
SELECT 'alembic_version' AS tbl, version_num::text AS val FROM alembic_version
UNION ALL SELECT 'pgvector_ext', extversion::text FROM pg_extension WHERE extname = 'vector'
UNION ALL SELECT 'hnsw_index', count(*)::text FROM pg_indexes WHERE indexdef ILIKE '%hnsw%'
UNION ALL SELECT 'sequences', count(*)::text FROM pg_sequences
UNION ALL SELECT 'users', count(*)::text FROM users
UNION ALL SELECT 'vehicles', count(*)::text FROM vehicles
UNION ALL SELECT 'service_providers', count(*)::text FROM service_providers
UNION ALL SELECT 'roadside_bookings', count(*)::text FROM roadside_bookings
UNION ALL SELECT 'agent_execution_records', count(*)::text FROM agent_execution_records
UNION ALL SELECT 'documents', count(*)::text FROM documents
UNION ALL SELECT 'document_chunks', count(*)::text FROM document_chunks;
"@
    $results = $verifySql | docker compose exec -T postgres sh -c "psql -U `"`$POSTGRES_USER`" -d $TestDb -t -A -F ':'"
    if ($LASTEXITCODE -ne 0) {
        throw "Verification query failed against '$TestDb'."
    }
    Write-Host "RESTORE_VERIFICATION_RESULTS:"
    $results | ForEach-Object { Write-Host $_ }
} finally {
    docker compose exec -T postgres rm -f /tmp/verify_restore.dump 2>$null | Out-Null
    "DROP DATABASE IF EXISTS $TestDb;" | docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres' 2>$null | Out-Null
    if ($tempPlain -and (Test-Path $tempPlain)) {
        Remove-Item -Path $tempPlain -Force
    }
}
