# 17 Security, access and data governance

**Starts in phase 0 (plan 03 closes the open doors), runs through phase 5.** Depends on 04, 08.

**Suggested model:** Opus for authentication, authorisation and their tests. **Fable** for the threat model (step A) and for a review of the finished access-control code before any outside user gets an account. Sonnet for the licence register, the audit log plumbing and documentation. An **independent human security review** is required before phase 5's gate; a model review does not replace it.

## Goal

Only the right people see restricted data and operations; every source is used within its licence; personal data is handled under a written rule; what users did is on record; and the system would pass an external review.

## Read first

- CURRENT_ARCHITECTURE.md §9 (risks)
- `docs/DECISIONS.md` D-021 (licence findings), D-022 and D-025 (privacy choices)
- `docs/PROVENANCE.md` "Licence conditions to watch"
- Plan 04 (`app_user`, `api_token`, `audit_log`, `access_class`), plan 08 conventions

## A. Threat model (write first: `docs/THREAT-MODEL.md`)

1. Assets: the collected data (some irreplaceable), credentials to providers (the NAP permission is tied to an account and valid to 2029), restricted data (smart meters, 112 detail, infrastructure dependencies), the alert channel (a false alarm sent in the system's name), availability during a crisis.
2. Actors and paths: anonymous internet users (scraping, denial of service, probing), a logged-in user exceeding their role, a compromised provider feed (malformed or malicious payloads: XML entity expansion, zip bombs, oversized responses), a compromised dependency, loss of the host, a mistake by an operator or an agent session.
3. For each: current control, gap, planned control and the plan that delivers it. Keep it to four pages; review it at every phase gate.
4. **This repository is public.** The threat model lists classes of weakness and controls, not exploitable specifics of the live host. Host addresses, network ranges, account names and open findings live in a private place the owner chooses (PLAN.md O-6).

## B. Identity and sessions

5. Local accounts first: `app_user` with `argon2id` password hashes (`argon2-cffi`), minimum length 12, no composition rules, lockout with back-off after 5 failures per account and per IP.
6. Sessions: opaque random id in a cookie (`Secure`, `HttpOnly`, `SameSite=Lax`), server-side session table with expiry (12 h idle, 7 days absolute), rotation on login. CSRF: `SameSite` plus a custom header required on state-changing requests.
7. API tokens for scripts and other systems: random 32 bytes, shown once, stored as SHA-256, scoped (`read`, `read:restricted`, `write:scenarios`, `ops`), expiring, revocable; `last_used` recorded.
8. Second factor (TOTP) required for roles `operator` and `admin`.
9. Single sign-on later through OpenID Connect (`oidc_sub` column exists): the institute's identity provider or the state's (*find out what the first user institutions use before choosing*). Keep the session layer independent of how the user was authenticated.
10. Account life cycle: created by an admin, tied to a named person and institution, reviewed every 6 months (a report lists accounts unused for 90 days).

## C. Authorisation

11. Roles: `viewer` (public + restricted data of their institution's grant), `analyst` (+ scenarios, dashboards editing, exports), `operator` (+ acknowledge alerts, operations pages), `admin` (+ users, rules, subscriptions).
12. Data classes: `public`, `restricted`, `internal` on `source`, `series`, `entity`, `event`, `scenario`, `dashboard`. A user has a set of allowed classes and optionally a set of allowed sources within `restricted` (grants per institution: table `grant(user_or_org, source_id)`).
13. Enforcement in one place: `api/deps.py` computes `Access(user)`; every `store` query function that returns classed data takes it as a required argument and filters in SQL. A test walks the router table and fails for any endpoint returning classed data whose handler does not pass `Access`.
14. Derived data inherits the most restrictive class of its inputs (indicators, scenario results, exports, tiles: restricted layers get their own tile endpoints, never mixed into public tiles).
15. Identifier probing: unknown and forbidden ids both return 404.
16. Row-level security in PostgreSQL as a second wall for the read-only role used by Grafana and analysts: policies on `obs`/`series` joining `access_class`. (Optional; do it if analysts get direct database access.)

## D. Hardening

17. Edge (Caddy): TLS 1.2+, HSTS, security headers, a strict Content-Security-Policy (self only; no inline scripts), request size limits, per-IP rate limits, access log. Port 80 redirects.
18. API: input validation by Pydantic; query timeouts; response size caps; no stack traces; dependency pinning with hashes (`uv lock`); `pip-audit` and `npm audit` in CI; Dependabot or Renovate.
19. Ingest: parse XML with `defusedxml`; cap response sizes and decompressed sizes; never `pickle.load` anything from `data/` (remove the remaining pickles with plan 06); never execute or `eval` provider content; treat file names from providers as untrusted (the `out_path` sanitiser exists; keep using it).
20. Secrets: stay in `configs/secrets.env` with file permissions limited to the service account (check ACLs on sentinel); move TLS keys out of `data/` (Caddy manages its own store); rotate provider credentials that were ever copied between projects (the secrets file notes they were copied from another project's `.env`); never log secrets (the redaction tests exist; extend them to the API log).
21. Host: database and Grafana on localhost only; firewall allows 80/443 only; automatic security updates with a planned window; the service account is not an administrator.
22. Backups (plan 01) contain restricted data and keys: restrict the backup folders; encrypt the off-machine copy (`age` or 7-Zip AES with a key kept by the owner).
23. Agents and people: the rules of plan 00 §1; additionally no agent session gets production admin credentials for the app, and destructive database statements on production need the owner present.

## E. Audit

24. `audit_log` rows for: login success and failure, token creation and use from a new IP, access to `internal` data, exports, scenario runs, alert acknowledgement, changes to users, roles, rules, subscriptions, dashboards. No request bodies with personal data. Retain 2 years.
25. An admin page lists recent audit events and can export them. A weekly digest of unusual activity (many 404s on ids, exports above a size) goes to the team as a system alert.

## F. Licences and attribution

26. A licence register generated from `source`: licence, link, attribution text, what is allowed (show on the site, give through the API, redistribute in bulk, commercial use), and the open question if any. Page `/about/data` renders it in both languages.
27. Until settled, sources with `watch` set are at most `restricted` and are excluded from bulk download endpoints. Current list to settle (from D-021, D-025, D-026): ELES, Borzen, NIB, NAP feeds (granted for our use: check the permission's wording on redistribution), goriva.si, SPIN (URSZR), DEM, the 2014 and 2019–20 crawled feeds, ENTSO-E beyond its free re-use list, JAO; non-commercial only: E-OBS, free Open-Meteo; share-alike: OpenHolidays, OpenStreetMap.
28. A template letter (Slovenian) asking a publisher for written terms: what we collect, how we show it, who can access it, the attribution we will print. Track requests and answers in a table in the private notes; record outcomes as decisions.
29. The API returns attribution with data (plan 08); exports and reports print it; the map shows it for visible layers.

## G. Personal data

30. Write `docs/DATA-PROTECTION.md`: which datasets can relate to people (smart-meter loads per connection point; 112 incidents; accident records; any free text from feeds), the rule applied to each (pseudonymous numbering with the mapping kept offline; coarse positions; no free text; no medical positions; aggregation thresholds for small counts), who decided, and the retention period.
31. Aggregation rule for public views: no statistic about fewer than 5 units (meters, incidents with personal context) in a cell.
32. Ask the institute's data-protection officer to read the document before any outside user is admitted; record the outcome. Agreements with data providers (Elektro Primorska for the meter data) are attached there, not in the repository.
33. A deletion procedure: how a dataset is removed from bronze, store, lake, backups and derived products when a provider withdraws permission. Test it once on a small source in a scratch copy.

## H. Availability

34. State a target (suggest 99.5 % monthly for the app during phase 5, with planned windows announced) and measure it with an outside probe (plan 18). During a crisis the read path must survive load: static shell and cached `latest`/`alerts` responses served by Caddy even when the API is slow.
35. A one-page incident procedure: who is called, how to put the site in read-only or public-off mode, how to revoke all sessions and tokens, how to restore.

## Acceptance checks

- [ ] Threat model and data-protection documents exist and were read by the owner (and the DPO for the latter).
- [ ] The authorisation walk test (step 13) is in CI and fails when a handler forgets `Access`.
- [ ] An account with role `viewer` and no grants sees no restricted series, event, tile or export; verified by an automated test that calls every GET endpoint with fixture ids of each class.
- [ ] `pip-audit` and `npm audit` clean or with documented exceptions; lock files with hashes.
- [ ] No pickle is loaded anywhere (`grep`), XML parsed with `defusedxml` everywhere (`grep` for `xml.etree` in `ingest/`).
- [ ] The licence page lists every source; no `watch` source is `public`.
- [ ] External review done; findings fixed or accepted in writing.

## Pitfalls

- Access checks added per endpoint by hand get forgotten. The single `Access` argument and the walk test are the design; do not bypass them for "internal" endpoints.
- Caching and access control: cache keys must include the access set (plan 08 step 8), and Caddy must not cache `private` responses.
- Tiles are easy to overlook: a restricted layer in a public tile leaks everything.
- A public repository plus detailed operations documentation is a map for an attacker. Keep host specifics out.

## Out of scope

Certification (ISO 27001 and similar). Classified data: the system is for public and restricted unclassified data only; say so on the about page.
