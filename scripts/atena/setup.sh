#!/bin/bash
# Install or update the backup collector on atena in ~/soca-fm. No root needed: uv (in ~/.local/bin)
# brings its own Python 3.12, the same version as on sentinel; the system's Python 3.8 is not used.
# It polls the current-data feeds in parallel with sentinel and reports when sentinel is down.
#
# An update of the code alone is "git pull": the supervisor starts again by itself. After this
# script has built a new environment, the running supervisor still uses the old one: stop it
# (its jobs go on) and cron starts it with the new one within five minutes; then restart the jobs
# one at a time with "python -m soca_fm.jobs restart <job>", while sentinel is collecting.
set -e
branch=${1:-main}
cd ~
[ -d soca-fm ] || git clone -q --branch "$branch" https://github.com/klemenkenda/soca-fm.git
cd soca-fm
git pull -q --ff-only
uv=~/.local/bin/uv
[ -x "$uv" ] || curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
[ -d .venv312 ] || "$uv" venv -q --python 3.12 .venv312
"$uv" pip install -q --python .venv312/bin/python "requests[socks]>=2.31" "pandas>=2.0" numpy "pyarrow>=14" beautifulsoup4 lxml "defusedxml>=0.7" "psutil>=5.9" pytest
echo "$PWD/src" > "$(.venv312/bin/python -c 'import site; print(site.getsitepackages()[0])')/soca_fm.pth"
mkdir -p configs data/logs
touch configs/secrets.env && chmod 600 configs/secrets.env
grep -q '^SOCA_FM_SITE_URL=' configs/secrets.env || echo "configs/secrets.env: add SOCA_FM_SITE_URL=https://<the site>, or sentinel is not watched"
chmod +x scripts/atena/start.sh
line="$PWD/scripts/atena/start.sh"
crontab -l 2>/dev/null | grep -vF "$line" > /tmp/cron.$$ || true
printf '@reboot %s\n*/5 * * * * %s\n' "$line" "$line" >> /tmp/cron.$$
crontab /tmp/cron.$$ && rm /tmp/cron.$$
git log --oneline -1
.venv312/bin/python -V
crontab -l
