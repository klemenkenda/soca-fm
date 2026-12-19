"""Central scheduler for everything that runs on sentinel (and its backup on atena).

  services.py    what runs, how often, how stale it may get  <- add a new live source here
  supervisor.py  starts, restarts and watches the jobs; one process per machine
  child.py       wrapper around one job: records start, writes, errors and exit
  alerts.py      open problems, e-mail
  plan.py        which one-off downloads still have work left
  pull_backup.py fills gaps in the live feeds from atena

  python -m soca_fm.jobs run                 the supervisor (started at boot)
  python -m soca_fm.jobs status              one line per job
  python -m soca_fm.jobs restart nap         stop the job; the supervisor starts it again
  python -m soca_fm.jobs pause nap | resume nap
  python -m soca_fm.jobs reload              restart the supervisor itself (jobs keep running)
  python -m soca_fm.jobs test-mail           send a test alert
"""
