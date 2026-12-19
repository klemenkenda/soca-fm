# Resume the ARSO downloads paused on 2026-12-19, when ARSO's server 193.2.208.24
# (meteo, potresi, vode, gis.arso.gov.si) stopped answering sentinel.
# All jobs run on sentinel and share one gate (src\soca_fm\ingest\_arso_net.py): one request
# at a time, 20 s apart, a daily limit, and a fallback through an ssh tunnel to atena.
# Only one job works at a time: backfills run one after another, and the small feeds take
# their turn between two station-years of a running backfill.
# Checks first that ARSO answers, directly or through atena (two requests).
#   -Force   restart even if the check fails
param([switch]$Force)
$root = 'D:\Users\Klemen\soca-fm'
Set-Location $root

& .venv\Scripts\python.exe -X utf8 -m soca_fm.ingest._arso_net 2>&1 | ForEach-Object { "$_" }
$ok = $LASTEXITCODE -eq 0
if (-not $ok -and -not $Force) { 'ARSO unreachable, also through atena: nothing restarted (use -Force to restart anyway)'; return }

$running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'soca_fm\.ingest (arso|bulk --profile noauth --lanes arso)' }
if ($running) { 'ARSO processes already running, nothing restarted:'; $running | ForEach-Object { "  $($_.ProcessId) $($_.CommandLine)" }; return }

$py = '.venv\Scripts\python.exe -X utf8 -m soca_fm.ingest'
$jobs = [ordered]@{
    'arso_live --loop'                              = 'arso_live_loop.log'
    'bulk --profile noauth --lanes arso_meteo'      = 'bulk_arso_meteo_restart.log'   # resumes: finished chunks are skipped
    'arso_hydro --mode stations --wait-wfs 12'       = 'arso_hydro_wfs_wait.log'
}
foreach ($cmd in $jobs.Keys) {
    $line = "cmd /c cd /d $root && $py $cmd >> data\logs\$($jobs[$cmd]) 2>&1"
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $line }
    "started $cmd (pid $($r.ProcessId))"
}
Enable-ScheduledTask -TaskName 'SOCA-FM arso_potresi' | Out-Null
Start-ScheduledTask -TaskName 'SOCA-FM arso_potresi'
'SOCA-FM arso_potresi enabled and started'
