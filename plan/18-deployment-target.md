# 18 Deployment target, monitoring and the move off the workstation

**Decide the host in phase 0; prepare in phases 1–4; move in phase 5.** Depends on 01, 04, 08.

**Suggested model:** Opus. The work touches live machines, networking and a data migration with a cut-over; it needs caution more than speed. Sonnet for the compose files, Caddyfile, Grafana provisioning and runbook text once the layout is decided. The owner must be present for the cut-over.

## Goal

The twin's serving side (database, API, rules, web app) runs on a server meant for it, starts by itself, is monitored from outside, and can be rebuilt from documented steps. sentinel remains what it is good at: collecting, batch work and the GPU.

## Read first

- `DEPLOYMENT.md`, plan 01, plan 04 "Installation", plan 08 "Stack"
- CURRENT_ARCHITECTURE.md §2, §9
- PLAN.md O-2

## A. Decide

1. Options to put to the owner, with what each needs:

   | Option | For | Against |
   |---|---|---|
   | **Linux VM or server at the institute** (recommended) | Same network as sentinel and atena; control; no data leaves | Someone must patch it; ask the computing centre about backups and monitoring they offer |
   | State cloud / ministry hosting | Closer to the users; may be required later for official use | Slow to obtain; rules on software and data; needs an agreement |
   | Stay on sentinel | No move | A Windows workstation: unplanned restarts, no containers without a login, shared with experiments |
   | atena | Exists | Ubuntu 20.04 without root, shared with other projects' containers |

   Sizing for the recommended option: 8 cores, 64 GB RAM, 1 TB SSD (database about 50 GB compressed plus lake and growth), a second disk or share for backups, a public name and ports 80/443, Ubuntu 24.04 LTS, Docker with the Compose plugin. Root or a deploy account with Docker rights.
2. Decide the split. Recommended:

   | Runs on | Components |
   |---|---|
   | **twin host** (new) | PostgreSQL, loader, rules engine, notifier, API, scenario worker, web app, Caddy, Grafana |
   | **sentinel** | all connectors and the scheduler, bronze archive, lake builds, forecast worker (GPU), exports for training |
   | **atena** | backup pollers, ARSO route, watchdog of sentinel; also off-machine backup target |

   Bronze files travel from sentinel to the twin host for loading: the loader's notice directory and the files are synchronised (step C6). The alternative, loader on sentinel writing to a remote database, is simpler and acceptable if the link is reliable: decide by measuring.

## B. Packaging

3. One image for all Python services: `deploy/Dockerfile` (Python 3.12 slim, `uv sync --frozen --extra db --extra api --extra lake`, non-root user, `ENTRYPOINT ["python","-m"]`). Web app built in a Node stage and copied into the Caddy image.
4. `deploy/compose.yml`: services `db` (`timescale/timescaledb-ha:pg17`, volume, health check, localhost port only), `api` (2 replicas or uvicorn workers), `loader`, `rules`, `notify`, `scenario-worker`, `web` (Caddy with the built app and reverse proxy rules), `grafana`, `backup` (cron-like container running `pg_dump` and file sync). `restart: unless-stopped`, memory limits, log rotation (`max-size`), secrets through an env file outside the repository with mode 600.
5. `deploy/Caddyfile`: site address from an environment variable; `/api/*` → api, `/grafana/*` → grafana, everything else static with long cache for hashed assets and `no-cache` for `index.html`; compression; security headers (plan 17 step 17); rate limits. *This is also step 10 of plan 08 ("Caddy routes `/api/v1/*` to the API and everything else to the pages"), moved here by D-053: until it exists, sentinel's own web server holds ports 443 and 80, serves the application and passes `/api/v1` on (D-040, D-050).*
6. Migrations are a manual step: `docker compose run --rm api alembic upgrade head`. Never on container start.
7. Configuration: everything through `SOCA_FM_*` variables (plan 02). A `deploy/.env.example` lists them without values.

## C. Moving

8. Rehearse on a scratch VM or on sentinel's WSL first: bring the stack up empty, run migrations, registry sync, load one day of bronze, open the app.
9. Database move: `pg_dump -Fc` on sentinel → copy → `pg_restore -j 8` on the new host. Time it in rehearsal. (Rebuilding from bronze is the fallback and the proof that the loader is complete.)
10. Bronze synchronisation sentinel → twin host: `rsync` over ssh every minute for `data/outbox` and the files the notices name (a small script that reads notices, copies the files, then the notice; idempotent), or a file share mounted read-only on the twin host. A nightly full `rsync --checksum` of `raw/` for `db` sources as reconciliation. Lake parts are synchronised after each build.
11. Cut-over, with the owner present, in a quiet hour:
    1. Lower the DNS TTL a day before.
    2. Stop loader and rules on sentinel; final dump and restore, or let the new host's loader catch up from synchronised notices and compare `series_latest` on both for a sample.
    3. Start loader, rules, API on the new host; run the verify tool (plan 06 step 16) on a sample.
    4. Switch DNS (or the institute's reverse proxy) to the new host; keep the old site answering on sentinel under another name for two weeks.
    5. Watch alerts, loader lag and latency for a day. Roll back by switching DNS back; nothing on sentinel was deleted.
12. After two stable weeks: remove the database service, Caddy and the API from sentinel; close ports 80 and 443 there; update DEPLOYMENT.md.

## D. Monitoring

13. **From outside**: a probe every minute against `/api/v1/ready` and the app's shell from a machine that is not the host (atena is available; a hosted uptime service is better because it is outside the institute). Alert by mail and, for the duty phone, SMS or a push service (owner's choice). This is the availability measurement of plan 17 step 34.
14. **Inside**: Grafana boards on `twin_ro` and on a small `metrics` table written by each service every minute (requests, latency percentiles, loader lag, queue depth, rule evaluations, notifications sent, forecast cycle time). A table is enough; add Prometheus only if the table stops being enough.
15. **Logs**: JSON lines to stdout, collected by Docker with rotation; one place to read them (`docker compose logs` at first; Loki only if needed). Request ids flow from Caddy through the API to the database comment (`SET application_name`).
16. **Alerts about the platform** are `system` alerts like the rest (plan 11): database down, loader lag over 5 min, queue stuck, disk under 15 %, certificate expiring in under 14 days, backup older than 36 h, probe failing, clock offset.
17. **Dead-man's switch**: the scheduler on sentinel and the rules engine on the twin host each ping the other's health endpoint and atena pings both; if the thing that sends alerts is itself down, someone still hears about it.

## E. Runbooks (in DEPLOYMENT.md)

18. One short section each, tested by actually doing it: deploy a new version; roll back a version (image tags are git commits); run a migration; restore the database from a dump; rebuild the database from bronze; restore bronze from backup; rotate a provider credential; add a user; disable outbound notifications; put the site in public-off mode; replace the host (full rebuild from an empty machine: time it once).
19. A quarterly drill: restore last night's backup onto a scratch database and run the verify tool.

## F. Releases

20. CI builds and pushes images tagged with the commit on merge to `main` (GitHub Container Registry; the repository is public, so images contain no secrets and no data).
21. Deploy = `git pull` in the deploy folder (compose and Caddy files), `docker compose pull`, migration if any, `docker compose up -d`. A script `deploy/deploy.sh` does this and records the deployed commit in a `deployment` table. Staging = the same compose on sentinel's WSL or a second VM with a copy of the data; changes to rules, alerts and migrations go there first.
22. Connectors on sentinel keep deploying by `git pull` under the scheduler as now.

## G. Before outside users are admitted

Moved here from plan 17 (owner, 2026-12-20): these concern production, not the code, and wait until there is a production to speak of. Plan 17's step numbers are in brackets.

23. The owner reads `docs/THREAT-MODEL.md` and `docs/DATA-PROTECTION.md` and settles the open points of the latter (§6: retention, the agreement for the smart-meter data, the contact for the site).
24. The institute's data-protection officer reads `docs/DATA-PROTECTION.md`; the outcome is recorded in its §7 (17: 36). The deletion procedure is tried once on a small source in a scratch copy (17: 37).
25. A review of security by somebody outside the team; findings fixed or accepted in writing (the phase 5 gate).
26. Edge: TLS, HSTS, security headers, a strict Content-Security-Policy, request size limits, limits per address, access log (17: 21). The site keeps answering from the edge's cache when the API is slow (17: 38).
27. Secrets readable by the service account only; provider credentials that were ever copied between projects are changed; the service account is no administrator; database and Grafana on localhost; the firewall lets 80 and 443 through and nothing else (17: 24, 25).
28. Backups hold restricted data and keys: the folders are restricted and the copy that leaves the machine is encrypted (17: 26). It then also holds the keys of the second factor.
29. Letters to the publishers whose terms are open (`docs/LICENCES.md`, column "To settle"); answers recorded as decisions (17: 32).
30. A login client at Google and one login with a real Google account, when Google is wanted: the owner decided on 2026-12-20 that GitHub is enough for now, and a provider without a client is off. (GitHub, `bootstrap-admin` and the second factor are tried on sentinel with D-040.)
31. **Notifications switched on** (moved here from plan 11 by the owner, 2026-12-21: no subscribing for now). The engine runs `rules run --quiet` and writes alerts that nobody is told about. First write what waited for it (from plan 11, D-095): the area filter of a subscription (`queries.alerts.areas_of` finds the municipality or region) and one mail per area and quantity instead of one per station. Then, in this order: take `--quiet` from the job `rules` (`jobs/services.py`); subscribe the team (`python -m soca_fm.rules subscribe --to ADDRESS --team`), which gets hazard alerts first; watch a week of messages; then set `SOCA_FM_RULES_OUTBOUND=1`, after which hazard alerts reach outside subscribers and CAP messages say `Actual` instead of `Test` (D-061, D-063).

## Acceptance checks

- [ ] Part G: each point done or accepted in writing by the owner, with a date.

- [ ] A written decision on the host (D-0xx) with the owner's name and date.
- [ ] Rehearsal log: from empty machine to working app, with timings.
- [ ] After cut-over: `verify` sample equal; alert history and users present. *(The old site is retired two weeks later: backlog, plan 20.)*
- [ ] Reboot of the twin host: everything back within 5 min without a login; the outside probe recorded the gap.
- [ ] Every runbook was executed once and the date noted beside it.
- [ ] The outside probe runs and its first day of data is read. *(30 days that meet the availability target: backlog, plan 20.)*
- [ ] Killing the rules engine triggers the dead-man alert within 5 min.

## Pitfalls

- Moving the database but leaving the loader far from the files, or the files far from the loader, creates the latency the redesign removed. Measure end-to-end (file written → alert) after the move; the target stays under 2 min.
- Time zones and locales in containers: set `TZ=UTC` for services; display conversion is the front end's job.
- TimescaleDB versions must match between dump and restore hosts (restore with `timescaledb_pre_restore()` / `post_restore()`); read the current TimescaleDB migration notes before the rehearsal.
- Do not expose PostgreSQL or Grafana ports publicly, ever, "just for a moment".
- The institute's firewall may block outgoing mail or the probe; test both early.
- Windows line endings in shell scripts copied from sentinel break in containers (`.gitattributes` exists; make sure `deploy/*.sh` is `eol=lf`).

## Out of scope

Kubernetes, multi-node database, geographic redundancy. Revisit only when the availability target or the load measurably demands it.
