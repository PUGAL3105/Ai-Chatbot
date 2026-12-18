<#
.SYNOPSIS
    Registers a daily 02:00 AM Windows Scheduled Task for encrypted PostgreSQL backups.
#>
param(
    [string]$TaskName = "RoadRescue-PostgresDailyBackup",
    [string]$RepoRoot = "C:\chatbot",
    [string]$RunAt = "02:00"
)

$ErrorActionPreference = "Stop"

$scriptPath = Join-Path $RepoRoot "scripts\backup_postgres.ps1"
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`" -OutputDir `"$RepoRoot\backups`" -KeepDays 14 -Encrypt" `
    -WorkingDirectory $RepoRoot

$trigger = New-ScheduledTaskTrigger -Daily -At $RunAt
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Description "Daily encrypted PostgreSQL + pgvector backup for Road Rescue AI Chatbot" -Force
Write-Host "Registered scheduled task '$TaskName' at $RunAt daily."
