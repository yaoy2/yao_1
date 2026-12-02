# Register the M14 <-> iCloud CalDAV sync as a per-user background task (starts at Windows logon).
# Credentials stay outside Git in the env file: M14_CALDAV_USERNAME and M14_CALDAV_PASSWORD (app-specific).
param(
    [string]$EnvFile = (Join-Path $env:LOCALAPPDATA 'M14\icloud\icloud.env'),
    [ValidateRange(20, 86400)][int]$Interval = 1800,
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$taskName = 'M14 iCloud Sync'
if ($Remove) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed $taskName."
    return
}
$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo '.venv-m14\Scripts\pythonw.exe'
if (!(Test-Path -LiteralPath $pythonw)) { throw 'Run scripts/setup_m14.ps1 first to create .venv-m14.' }
if (!(Test-Path -LiteralPath $EnvFile)) { throw "Missing $EnvFile with M14_CALDAV_USERNAME and M14_CALDAV_PASSWORD." }
$log = Join-Path (Split-Path -Parent $EnvFile) 'sync.log'
$worker = Join-Path $repo 'scripts\m14_calendar_sync.py'
$arguments = '-X utf8 -B "{0}" --env-file "{1}" --interval {2} --log-file "{3}"' -f $worker, $EnvFile, $Interval, $log
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description 'M14 todos and events <-> iCloud CalDAV (iPhone Reminders and Calendar).' -Force | Out-Null
Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $taskName
Write-Host "Registered and started $taskName. Log: $log"
