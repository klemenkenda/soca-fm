# Resume the ARSO downloads paused on 2026-12-19, when ARSO's server 193.2.208.24
# (meteo.arso.gov.si, potresi.arso.gov.si) stopped answering sentinel (from 12-18 ~22:00).
# Checks that ARSO answers first; restarts with the same command lines and logs as before.
#   -Force   restart even if the check fails
param([switch]$Force)
$root = 'D:\Users\Klemen\soca-fm'
Set-Location $root

$ok = $true
foreach ($u in 'https://potresi.arso.gov.si/sc/potresi/public', 'https://meteo.arso.gov.si/') {
    $code = & curl.exe -s -o NUL --max-time 20 -w '%{http_code}' $u
    "$code  $u"
    if ($code -ne '200') { $ok = $false }
}
if (-not $ok -and -not $Force) { 'ARSO still unreachable from sentinel: nothing restarted (use -Force to restart anyway)'; return }

$running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'soca_fm\.ingest (arso|bulk --profile noauth --lanes arso)' }
if ($running) { 'ARSO processes already running, nothing restarted:'; $running | ForEach-Object { "  $($_.ProcessId) $($_.CommandLine)" }; return }

$py = '.venv\Scripts\python.exe -X utf8 -m soca_fm.ingest'
$jobs = [ordered]@{
    'arso_live --loop'                              = 'arso_live_loop.log'
    'bulk --profile noauth --lanes arso_meteo'      = 'bulk_arso_meteo_restart.log'   # resumes: finished chunks are skipped
    'arso_hydro --mode stations --wait-wfs 3'       = 'arso_hydro_wfs_wait.log'
}
foreach ($cmd in $jobs.Keys) {
    $line = "cmd /c cd /d $root && $py $cmd >> data\logs\$($jobs[$cmd]) 2>&1"
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $line }
    "started $cmd (pid $($r.ProcessId))"
}
Enable-ScheduledTask -TaskName 'SOCA-FM arso_potresi' | Out-Null
Start-ScheduledTask -TaskName 'SOCA-FM arso_potresi'
'SOCA-FM arso_potresi enabled and started'
