#!/bin/bash
# Start the backup job supervisor on atena. Called by cron at boot and every 5 minutes;
# does nothing if it is already running. Setup: scripts/atena/setup.sh
cd "$(dirname "$0")/../.." || exit 1
export SOCA_FM_ROLE=atena
export SOCA_FM_NO_COMPACT=1        # keep single polls: sentinel picks the ones it misses
export SOCA_FM_ATENA_HOST=         # this is atena: no tunnel to itself
mkdir -p data/logs
exec .venv/bin/python -X utf8 -m soca_fm.jobs run >> data/logs/supervisor.log 2>&1
