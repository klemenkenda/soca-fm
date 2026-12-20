# Check that ARSO answers (directly or through atena, two requests) and try its jobs again at once.
# The job supervisor (python -m soca_fm.jobs) runs all ARSO jobs and retries them by itself;
# this only skips the wait after an outage.
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path      # the checkout this script is in
& .venv\Scripts\python.exe -X utf8 -m soca_fm.ingest._arso_net 2>&1 | ForEach-Object { "$_" }
if ($LASTEXITCODE -ne 0) { 'ARSO unreachable, also through atena: nothing restarted'; return }
& .venv\Scripts\python.exe -X utf8 -m soca_fm.jobs restart arso_live arso_potresi
& .venv\Scripts\python.exe -X utf8 -m soca_fm.jobs status
