# Register the job scheduler (python -m soca_fm.jobs run) with Windows Task Scheduler on sentinel.
# The task "SOCA-FM supervisor" starts at boot, whether or not anyone is logged on (S4U, no stored
# password), and is started again every 5 minutes if it is not running. Safe to run again.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path      # the checkout this script is in
$name = 'SOCA-FM supervisor'

$action = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $root -Argument (
    "/c cd /d $root && .venv\Scripts\python.exe -X utf8 -m soca_fm.jobs run >> data\logs\supervisor.log 2>&1")
$boot = New-ScheduledTaskTrigger -AtStartup
$again = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -Priority 5 `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType S4U
Register-ScheduledTask -TaskName $name -Action $action -Trigger $boot, $again -Settings $settings -Principal $principal `
    -Description 'Runs and watches all SOCA-FM downloads, pollers and the web site (src\soca_fm\jobs)' -Force | Out-Null
Start-ScheduledTask -TaskName $name
Start-Sleep 5
$t = Get-ScheduledTask -TaskName $name
"$name : $($t.State), $(@($t.Triggers).Count) triggers, runs as $me"
