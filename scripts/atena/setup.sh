#!/bin/bash
# Install or update the backup on atena in ~/soca-fm (no root needed, system Python 3.8).
# It polls the current-data feeds in parallel with sentinel and reports when sentinel is down.
set -e
branch=${1:-worktree-slovenia-ts-downloaders}
cd ~
[ -d soca-fm ] || git clone -q --branch "$branch" https://github.com/klemenkenda/soca-fm.git
cd soca-fm
git pull -q --ff-only
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check "requests[socks]>=2.31" "pandas>=2.0" numpy "pyarrow>=14" beautifulsoup4 lxml
echo "$PWD/src" > "$(.venv/bin/python -c 'import site; print(site.getsitepackages()[0])')/soca_fm.pth"
mkdir -p configs data/logs
touch configs/secrets.env && chmod 600 configs/secrets.env
chmod +x scripts/atena/start.sh
line="$PWD/scripts/atena/start.sh"
crontab -l 2>/dev/null | grep -vF "$line" > /tmp/cron.$$ || true
printf '@reboot %s\n*/5 * * * * %s\n' "$line" "$line" >> /tmp/cron.$$
crontab /tmp/cron.$$ && rm /tmp/cron.$$
git log --oneline -1
crontab -l
