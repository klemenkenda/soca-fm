# Archive ARSO's earthquake feed once a day on sentinel. ARSO keeps only the last ~30 days,
# so a gap of more than ~4 weeks loses events for good.
# Pulls the code, runs arso_potresi once, then registers the scheduled task
# "SOCA-FM arso_potresi" (daily 07:15). If a scheduled task already runs
# `bulk --profile daily`, which includes arso_potresi, no extra task is added.
$ErrorActionPreference = 'Stop'
$root = 'D:\Users\Klemen\soca-fm'
Set-Location $root
git pull -q
git log --oneline -1
if (-not (Test-Path "$root\src\soca_fm\ingest\arso_potresi.py")) {
    throw "arso_potresi.py is not in this checkout (branch $(git branch --show-current)): merge the arso-potresi branch first"
}

& "$root\.venv\Scripts\python.exe" -X utf8 -m soca_fm.ingest arso_potresi
if ($LASTEXITCODE -ne 0) {   # e.g. ARSO unreachable: schedule anyway, the feed keeps ~30 days
    Write-Warning "first arso_potresi run failed (exit $LASTEXITCODE); registering the task anyway"
}

$daily = Get-ScheduledTask | Where-Object {
    ($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -match 'profile daily' }
if ($daily) {
    "daily profile already scheduled ($($daily.TaskName -join ', ')): arso_potresi runs with it"
    return
}

$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument (
    "/c cd /d $root && .venv\Scripts\python.exe -X utf8 -m soca_fm.ingest arso_potresi " +
    ">> data\logs\arso_potresi.log 2>&1")
$trigger = New-ScheduledTaskTrigger -Daily -At 07:15
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 30)
$task = @{ TaskName = 'SOCA-FM arso_potresi'; Action = $action; Trigger = $trigger; Settings = $settings; Force = $true
           Description = 'Archive the ARSO earthquake feed (last ~30 days) into data\raw\arso_potresi' }
try {   # S4U: runs whether or not anyone is logged on, no stored password
    # not $env:USERDOMAIN: over SSH it names the network domain (E3), not the local account's machine
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $principal = New-ScheduledTaskPrincipal -UserId $me -LogonType S4U
    Register-ScheduledTask @task -Principal $principal | Out-Null
    "registered (runs whether or not you are logged on)"
} catch {
    Register-ScheduledTask @task | Out-Null
    "registered, but it runs only while $env:USERNAME is logged on (S4U failed: $($_.Exception.Message))"
}
Get-ScheduledTask -TaskName 'SOCA-FM arso_potresi' | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
