<#
.SYNOPSIS
    Creates, verifies, optionally encrypts, and optionally off-hosts a PostgreSQL + pgvector backup.
.DESCRIPTION
    Runs pg_dump -Fc inside the running postgres container using a PID-scoped temp path, verifies archive TOC
    with pg_restore --list, writes a SHA-256 checksum, optionally encrypts with AES-256-CBC + HMAC-SHA256
    (BACKUP_ENCRYPTION_KEY) with guaranteed plaintext cleanup, optionally uploads to HTTPS S3-compatible
    storage with head-object size verification, and safely prunes old backups while keeping at least 2 newest.
#>
param(
    [string]$OutputDir = "backups",
    [int]$KeepDays = 14,
    [switch]$Encrypt,
    [switch]$UploadOffHost,
    [string]$LogFile = ""
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir | Out-Null
}
if (-not $LogFile) {
    $LogFile = Join-Path $OutputDir "backup.log"
}

function Write-BackupLog {
    param([string]$Level, [string]$Message)
    $ts = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    $line = "$ts [$Level] $Message"
    Add-Content -Path $LogFile -Value $line
    Write-Host $line
}

function Send-FailureNotification {
    param([string]$ErrorMessage)
    $webhook = $env:BACKUP_ALERT_WEBHOOK_URL
    if ($webhook) {
        try {
            $body = @{ text = "Road Rescue PostgreSQL backup failed: $ErrorMessage" } | ConvertTo-Json -Compress
            Invoke-RestMethod -Uri $webhook -Method Post -ContentType "application/json" -Body $body -TimeoutSec 5 | Out-Null
        } catch {
            Write-BackupLog "WARN" "Failure webhook notification could not be delivered."
        }
    }
}

function Protect-BackupFile {
    param([string]$PlainPath, [string]$EncPath, [string]$Passphrase)
    $salt = New-Object byte[] 16
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($salt)

    $kdf = New-Object System.Security.Cryptography.Rfc2898DeriveBytes(
        $Passphrase, $salt, 100000, [System.Security.Cryptography.HashAlgorithmName]::SHA256
    )
    $keyBytes = $kdf.GetBytes(64)
    $encKey = $keyBytes[0..31]
    $macKey = $keyBytes[32..63]

    $aes = [System.Security.Cryptography.Aes]::Create()
    $aes.KeySize = 256
    $aes.Mode = [System.Security.Cryptography.CipherMode]::CBC
    $aes.Padding = [System.Security.Cryptography.PaddingMode]::PKCS7
    $aes.Key = $encKey
    $aes.GenerateIV()
    $iv = $aes.IV

    $plainBytes = [System.IO.File]::ReadAllBytes($PlainPath)
    $encryptor = $aes.CreateEncryptor()
    $cipherBytes = $encryptor.TransformFinalBlock($plainBytes, 0, $plainBytes.Length)

    $hmac = New-Object System.Security.Cryptography.HMACSHA256(,$macKey)
    $payload = New-Object byte[] ($salt.Length + $iv.Length + $cipherBytes.Length)
    [Buffer]::BlockCopy($salt, 0, $payload, 0, $salt.Length)
    [Buffer]::BlockCopy($iv, 0, $payload, $salt.Length, $iv.Length)
    [Buffer]::BlockCopy($cipherBytes, 0, $payload, $salt.Length + $iv.Length, $cipherBytes.Length)
    $tag = $hmac.ComputeHash($payload)

    $outStream = [System.IO.File]::Create($EncPath)
    try {
        $outStream.Write($payload, 0, $payload.Length)
        $outStream.Write($tag, 0, $tag.Length)
    } finally {
        $outStream.Dispose()
        $aes.Dispose()
        $hmac.Dispose()
        $kdf.Dispose()
        $rng.Dispose()
    }
}

$lockFile = Join-Path $OutputDir ".backup.lock"
$acquiredLock = $false

# Acquire PID-based lock with stale-lock recovery
if (Test-Path $lockFile) {
    $stale = $true
    try {
        $lockInfo = Get-Content -Path $lockFile -Raw | ConvertFrom-Json
        $existingPid = [int]$lockInfo.pid
        if ($existingPid -gt 0 -and $existingPid -ne $PID) {
            $proc = Get-Process -Id $existingPid -ErrorAction SilentlyContinue
            if ($null -ne $proc) {
                $stale = $false
                throw "Concurrent backup blocked: process PID $existingPid is already running."
            }
        }
    } catch {
        if ($_.Exception.Message -like "Concurrent backup blocked:*") {
            throw
        }
    }
    if ($stale) {
        Write-BackupLog "WARN" "Recovering stale backup lockfile."
        Remove-Item -Path $lockFile -Force -ErrorAction SilentlyContinue
    }
}

@{ pid = $PID; started_utc = (Get-Date).ToUniversalTime().ToString("o") } | ConvertTo-Json -Compress | Set-Content -Path $lockFile
$acquiredLock = $true

$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$containerTmp = "/tmp/chatbot_backup_${timestamp}_${PID}.dump"
$backupFile = Join-Path $OutputDir "chatbot_pgvector_$timestamp.dump"
$shaFile = "$backupFile.sha256"

try {
    Write-BackupLog "INFO" "Starting PostgreSQL + pgvector backup to $backupFile"
    docker compose exec -T postgres sh -c "pg_dump -U `"`$POSTGRES_USER`" -d `"`$POSTGRES_DB`" -Fc -f $containerTmp"
    if ($LASTEXITCODE -ne 0) {
        throw "pg_dump failed inside postgres container (exit=$LASTEXITCODE)."
    }

    # Verify archive integrity before copying out
    $tocLines = docker compose exec -T postgres pg_restore --list $containerTmp
    if ($LASTEXITCODE -ne 0 -or -not $tocLines) {
        throw "pg_restore --list integrity verification failed (exit=$LASTEXITCODE)."
    }

    docker compose cp "postgres:$containerTmp" $backupFile
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose cp failed (exit=$LASTEXITCODE)."
    }
    if (-not (Test-Path $backupFile) -or (Get-Item $backupFile).Length -eq 0) {
        throw "Copied backup file is missing or empty."
    }

    $hash = (Get-FileHash -Path $backupFile -Algorithm SHA256).Hash
    Set-Content -Path $shaFile -Value "$hash  $(Split-Path $backupFile -Leaf)"
    Write-BackupLog "INFO" "Verified dump integrity (SHA256=$hash, size=$((Get-Item $backupFile).Length) bytes)."

    $artifactToUpload = $backupFile
    if ($Encrypt) {
        $encKey = $env:BACKUP_ENCRYPTION_KEY
        if (-not $encKey -or $encKey.Length -lt 16) {
            throw "BACKUP_ENCRYPTION_KEY (min 16 chars) must be set when -Encrypt is enabled."
        }
        $encFile = "$backupFile.enc"
        Protect-BackupFile -PlainPath $backupFile -EncPath $encFile -Passphrase $encKey
        if (-not (Test-Path $encFile) -or (Get-Item $encFile).Length -eq 0) {
            throw "Encrypted backup file creation failed."
        }
        $encHash = (Get-FileHash -Path $encFile -Algorithm SHA256).Hash
        Set-Content -Path "$encFile.sha256" -Value "$encHash  $(Split-Path $encFile -Leaf)"
        $artifactToUpload = $encFile
        Write-BackupLog "INFO" "Encrypted backup created at $encFile (SHA256=$encHash)."
    }

    if ($UploadOffHost) {
        $s3Uri = $env:BACKUP_S3_URI
        if (-not $s3Uri -or $s3Uri -notmatch "^s3://([^/]+)(?:/(.*))?$") {
            throw "BACKUP_S3_URI must be a valid s3://bucket[/prefix] URI when -UploadOffHost is specified."
        }
        $bucket = $Matches[1]
        $prefix = if ($Matches[2]) { $Matches[2].TrimEnd("/") } else { "" }
        $leafName = Split-Path $artifactToUpload -Leaf
        $objectKey = if ($prefix) { "$prefix/$leafName" } else { $leafName }
        $destUri = "s3://$bucket/$objectKey"

        $endpointUrl = $env:BACKUP_S3_ENDPOINT_URL
        if ($endpointUrl) {
            $parsedEndpoint = $null
            if (-not [Uri]::TryCreate($endpointUrl, [UriKind]::Absolute, [ref]$parsedEndpoint)) {
                throw "Invalid BACKUP_S3_ENDPOINT_URL."
            }
            $epHost = $parsedEndpoint.Host.ToLowerInvariant()
            $isLocal = $epHost -in @("localhost", "127.0.0.1", "::1")
            if ($parsedEndpoint.Scheme -ne "https" -and -not $isLocal) {
                throw "Insecure S3 endpoint URL: HTTPS is required for non-local endpoints."
            }
        }

        $awsArgs = @("s3", "cp", $artifactToUpload, $destUri, "--sse", "AES256")
        if ($endpointUrl) {
            $awsArgs += @("--endpoint-url", $endpointUrl)
        }
        & aws @awsArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Off-host S3 upload failed (exit=$LASTEXITCODE)."
        }

        # Verify uploaded object via head-object
        $headArgs = @("s3api", "head-object", "--bucket", $bucket, "--key", $objectKey)
        if ($endpointUrl) {
            $headArgs += @("--endpoint-url", $endpointUrl)
        }
        $headJson = & aws @headArgs
        if ($LASTEXITCODE -ne 0 -or -not $headJson) {
            throw "Remote S3 verification (head-object) failed (exit=$LASTEXITCODE)."
        }
        $headMeta = $headJson | ConvertFrom-Json
        $expectedSize = (Get-Item $artifactToUpload).Length
        if ([int64]$headMeta.ContentLength -ne [int64]$expectedSize) {
            throw "Remote S3 size mismatch: expected=$expectedSize actual=$($headMeta.ContentLength)."
        }
        Write-BackupLog "INFO" "Uploaded and verified off-host S3 object ($destUri, size=$expectedSize bytes)."
    }

    # Safe retention pruning: only after full success, always preserve at least 2 newest backups
    $cutoff = (Get-Date).AddDays(-$KeepDays)
    $primaryExt = if ($Encrypt) { "*.dump.enc" } else { "*.dump" }
    $newestKeep = Get-ChildItem -Path $OutputDir -Filter $primaryExt |
        Sort-Object @{ Expression = "LastWriteTime"; Descending = $true }, @{ Expression = "Name"; Descending = $true } |
        Select-Object -First 2
    $protectedNames = @{}
    foreach ($item in $newestKeep) {
        $protectedNames[$item.Name] = $true
        $protectedNames["$($item.Name).sha256"] = $true
    }
    Get-ChildItem -Path $OutputDir -Filter "chatbot_pgvector_*" |
        Where-Object { -not $protectedNames.ContainsKey($_.Name) -and $_.LastWriteTime -lt $cutoff } |
        Remove-Item -Force

    Write-BackupLog "INFO" "Backup completed successfully: $artifactToUpload"
} catch {
    $msg = $_.Exception.Message
    Write-BackupLog "ERROR" $msg
    Send-FailureNotification -ErrorMessage $msg
    throw
} finally {
    # Always remove container temp file and plaintext dump/sha when -Encrypt is active
    docker compose exec -T postgres rm -f $containerTmp 2>$null | Out-Null
    if ($Encrypt) {
        if (Test-Path $backupFile) { Remove-Item -Path $backupFile -Force -ErrorAction SilentlyContinue }
        if (Test-Path $shaFile) { Remove-Item -Path $shaFile -Force -ErrorAction SilentlyContinue }
    }
    if ($acquiredLock -and (Test-Path $lockFile)) {
        Remove-Item -Path $lockFile -Force -ErrorAction SilentlyContinue
    }
}
