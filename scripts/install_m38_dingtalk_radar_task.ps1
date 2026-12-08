[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [ValidateSet('install', 'verify', 'uninstall')]
    [string]$Action = 'verify',
    [switch]$PrintSpec,
    [string]$PythonExe
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$collector = Join-Path $PSScriptRoot 'dingtalk_radar_sync.py'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$user = $identity.Name
$specs = @(
    [ordered]@{ Name = 'M38-DingTalk-Radar'; At = '08:30'; Interval = 'PT30M'; Duration = 'PT10H'; Args = 'run' },
    [ordered]@{ Name = 'M38-DingTalk-Radar-Reconcile'; At = '21:30'; Interval = $null; Duration = $null; Args = 'run --reconcile-today' }
)

if (($Action -ne 'uninstall' -or $PrintSpec) -and -not $PythonExe) {
    $PythonExe = (Get-Command pythonw.exe -CommandType Application).Source
}
if ($PrintSpec) {
    [ordered]@{
        Executable = $PythonExe
        WorkingDirectory = $root
        User = $user
        LogonType = 'Interactive'
        MultipleInstances = 'IgnoreNew'
        StartWhenAvailable = $true
        ExecutionTimeLimit = 'PT20M'
        Tasks = @($specs | ForEach-Object {
            [ordered]@{
                Name = $_.Name
                At = $_.At
                Interval = $_.Interval
                Duration = $_.Duration
                Arguments = '"{0}" {1}' -f $collector, $_.Args
            }
        })
    } | ConvertTo-Json -Depth 5
    return
}

foreach ($spec in $specs) {
    if ($Action -eq 'uninstall') {
        $existing = Get-ScheduledTask -TaskName $spec.Name -TaskPath '\' -ErrorAction SilentlyContinue
        if ($existing -and $PSCmdlet.ShouldProcess($spec.Name, 'Unregister scheduled task')) {
            Unregister-ScheduledTask -InputObject $existing -Confirm:$false -WhatIf:$false
        }
        continue
    }
    $arguments = '"{0}" {1}' -f $collector, $spec.Args
    if ($Action -eq 'verify') {
        $task = Get-ScheduledTask -TaskName $spec.Name -TaskPath '\'
        $trigger = $task.Triggers[0]
        $time = [datetime]::Parse($trigger.StartBoundary).ToString('HH:mm')
        if ($task.State -eq 'Disabled' -or $task.Actions.Count -ne 1 -or $task.Triggers.Count -ne 1 -or
            $task.Actions[0].Execute -ne $PythonExe -or $task.Actions[0].Arguments -ne $arguments -or
            $task.Actions[0].WorkingDirectory -ne $root -or
            $task.Principal.UserId -notin @($user, $user.Split('\')[-1], $identity.User.Value) -or
            $task.Principal.LogonType -ne 'Interactive' -or $task.Settings.MultipleInstances -ne 'IgnoreNew' -or
            -not $task.Settings.StartWhenAvailable -or $task.Settings.ExecutionTimeLimit -ne 'PT20M' -or
            $trigger.CimClass.CimClassName -ne 'MSFT_TaskDailyTrigger' -or $trigger.DaysInterval -ne 1 -or
            -not $trigger.Enabled -or $time -ne $spec.At -or
            ($spec.Interval -and ($trigger.Repetition.Interval -ne $spec.Interval -or
                                  $trigger.Repetition.Duration -ne $spec.Duration -or
                                  $trigger.Repetition.StopAtDurationEnd)) -or
            (-not $spec.Interval -and $trigger.Repetition.Interval)) {
            throw "Scheduled task does not match the M38 specification ($($spec.Name))."
        }
        $task | Select-Object TaskName, State
        continue
    }
    if ($PSCmdlet.ShouldProcess($spec.Name, 'Register scheduled task')) {
        $taskAction = New-ScheduledTaskAction -Execute $PythonExe -Argument $arguments -WorkingDirectory $root
        $trigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.Add([timespan]::Parse($spec.At)))
        if ($spec.Interval) {
            # New-ScheduledTaskTrigger exposes repetition only in the Once
            # parameter set, so assign the pattern to the daily trigger.
            $repeat = @{
                Namespace = 'Root/Microsoft/Windows/TaskScheduler'
                ClassName = 'MSFT_TaskRepetitionPattern'
                ClientOnly = $true
                Property = @{ Interval = $spec.Interval; Duration = $spec.Duration; StopAtDurationEnd = $false }
            }
            $trigger.Repetition = New-CimInstance @repeat
        }
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
        $registration = @{
            TaskName = $spec.Name
            TaskPath = '\'
            Action = $taskAction
            Trigger = $trigger
            Principal = $principal
            Settings = $settings
            Force = $true
            Confirm = $false
            WhatIf = $false
        }
        Register-ScheduledTask @registration | Out-Null
    }
}
