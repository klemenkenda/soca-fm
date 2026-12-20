# Pull the code and restart the SOCA-FM dashboard on sentinel. The job supervisor
# (python -m soca_fm.jobs) owns the dashboard process and starts it again.
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path      # the checkout this script is in
git pull -q
git log --oneline -1
& .venv\Scripts\python.exe -X utf8 -m soca_fm.jobs restart dashboard
Start-Sleep 25
Get-Content data\logs\dashboard.log -Tail 3
