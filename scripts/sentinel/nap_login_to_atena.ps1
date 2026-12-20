# Copy the NAP login (two lines of configs\secrets.env) from sentinel to the backup on atena and start
# its NAP pollers. To be run by the owner of the login. Shows key names only.
Set-Location (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path      # the checkout this script is in
# where to: SOCA_FM_ATENA_HOST (user@host) from the environment or configs\secrets.env
$to = $env:SOCA_FM_ATENA_HOST
if (-not $to) { $to = (@(Get-Content configs\secrets.env | Where-Object { $_ -match '^SOCA_FM_ATENA_HOST=' }) -replace '^SOCA_FM_ATENA_HOST=', '' | Select-Object -Last 1) }
if (-not $to) { throw 'SOCA_FM_ATENA_HOST is not set' }
$tmp = Join-Path $env:TEMP ("nap_" + [guid]::NewGuid().ToString('N'))
try {
    $lines = @(Get-Content configs\secrets.env | Where-Object { $_ -match '^NAP_(USERNAME|PASSWORD)=' })
    if ($lines.Count -ne 2) { throw 'NAP_USERNAME or NAP_PASSWORD missing in configs\secrets.env' }
    [IO.File]::WriteAllText($tmp, ($lines -join "`n") + "`n")
    ssh -n $to 'umask 077; rm -f soca-fm/configs/nap.new; touch soca-fm/configs/nap.new'
    scp -q $tmp "${to}:soca-fm/configs/nap.new"
    ssh -n $to 'cd soca-fm && umask 077 && (grep -v ^NAP_ configs/secrets.env; cat configs/nap.new) > configs/s.new && mv configs/s.new configs/secrets.env && rm configs/nap.new && py=.venv/bin/python && { [ ! -x .venv312/bin/python ] || py=.venv312/bin/python; } && SOCA_FM_ROLE=atena $py -m soca_fm.jobs resume nap traffic_nap && cut -d= -f1 configs/secrets.env'
} finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
