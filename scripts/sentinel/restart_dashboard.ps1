# Restart the SOCA-FM dashboard on sentinel (stops only processes running soca_fm.dashboard).
Set-Location D:\Users\Klemen\soca-fm
git pull -q
git log --oneline -1
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '-m soca_fm\.dashboard --port' -and $_.ProcessId -ne $PID } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; "stopped $($_.ProcessId)" }
Start-Sleep 2
$cmd = 'cmd /c cd /d D:\Users\Klemen\soca-fm && .venv\Scripts\python.exe -X utf8 -m soca_fm.dashboard --port 80 >> data\logs\dashboard.log 2>&1'
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine = $cmd}
"started pid $($r.ProcessId)"
Start-Sleep 6
Get-Content data\logs\dashboard.log -Tail 3
