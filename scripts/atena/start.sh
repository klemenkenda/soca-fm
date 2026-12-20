#!/bin/bash
# Start the backup job supervisor on atena. Called by cron at boot and every 5 minutes;
# does nothing if it is already running. Setup: scripts/atena/setup.sh
cd "$(dirname "$0")/../.." || exit 1
export SOCA_FM_ROLE=atena
export SOCA_FM_NO_COMPACT=1        # keep single polls: sentinel picks the ones it misses
export SOCA_FM_NO_OUTBOX=1         # no loader runs here: no notices for one (plan 06)
export SOCA_FM_ATENA_HOST=         # this is atena: no tunnel to itself
# The site this machine watches (SOCA_FM_SITE_URL) is in configs/secrets.env.
py=.venv/bin/python                # the system's Python 3.8, until setup.sh has built the current one
[ -x .venv312/bin/python ] && py=.venv312/bin/python
mkdir -p data/logs
exec "$py" -X utf8 -m soca_fm.jobs run >> data/logs/supervisor.log 2>&1
