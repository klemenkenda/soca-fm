# 17 Security, access and data governance

**Starts in phase 0 (plan 03 closes the open doors), runs through phase 5.** Plans 08 and 17 depend on each other, so this plan is done in two parts: **part 1 (the core) depends only on 04 and is merged before plan 08 starts; part 2 depends on 08.**

**Suggested model:** Opus for authentication, authorisation and their tests. **Fable** for the threat model (part A) and for a review of the finished access-control code before any outside user gets an account. Sonnet for the licence register, the audit log plumbing and documentation. An **independent human security review** is required before phase 5's gate; a model review does not replace it.

## State (2026-12-20): 🟢 done in the repository

Part 1 is written and tested against a local database (pull request "Plan 17 part 1"); the `/auth` endpoints are written on top of plan 08's skeleton (`api/routers/auth.py`, pull request "Plan 17: the /auth endpoints"). **Nothing is deployed, and no login was yet made against the real Google or GitHub**: the tests play both. The owner's choices about login and what came out differently from the first text are in `docs/DECISIONS.md` D-033. How to operate accounts is in DEPLOYMENT.md §3.10.

| Part | Steps | Needs | State |
|---|---|---|---|
| **1 Core** | A (threat model); B 5–8, 10–12 (schema, providers, invitations, the first admin, sessions, tokens, as a library `soca_fm/auth/` with a command line); C 14–16 (`Access` and the classed query argument); the write function of E 28 | 04 | 🟢 done; migration 0009 is on sentinel. The login clients and `bootstrap-admin` wait for the first start of the API (plan 18 G) |
| **2 After the API** | B 9 and 13 (second factor, review report); the `/auth/*` endpoints (plan 08); C 17–19; the walk test and the viewer test; D; the rest of E; F; G; H | 08 | 🟢 done in the repository, see below |

**Part 2, what is done in the repository** (pull request "Plan 17 part 2"; D-039):

| Step | State |
|---|---|
| 9 second factor | Done: `auth/totp.py`, migration 0011, the plain page `/auth/second-factor`. Never tried with a real authenticator app |
| 13 account review | Done: `python -m soca_fm.auth review` |
| 17, 19 and the viewer test | Done: `tests/test_access_rules.py`, in the CI job `database` |
| 18 derived data | A rule in `docs/DATA-PROTECTION.md`; nothing derived exists yet. Binds plans 13, 14, 16 |
| 20 row-level security | Not done (optional; analysts have no direct database access) |
| 21 edge | **Moved to plan 18 G** (before outside users are admitted): there is no Caddy yet |
| 22 API | Validation, time limits, size caps and plain errors are plan 08's. `pip-audit` runs in CI on what CI installs (clean on 2026-12-20, after plan 08 removed `orjson`, D-037); `.github/dependabot.yml` asks for updates weekly. A lock file with hashes comes with the image of plan 18 (`uv sync --frozen`); `npm audit` with the web application (plan 15) |
| 23 ingest | Done. XML through `ingest/xmlsafe.py`; unpacking of providers' archives stops at a limit (`ingest/limits.py`); the two cache files of the old dashboard are read by a loader that can build values only (`dashboard/plainpickle.py`). Tests forbid the standard XML parser, `pickle.loads`, `eval` and `exec` in `src/`. Not capped: the size of a plain answer before unpacking (a time limit bounds it; the connector contract of plan 09 is the place) |
| 24–27 secrets, host, backups, people | **Moved to plan 18 G** (before outside users are admitted): they are about the production host |
| 28 audit rows | Logins, refusals, invitations, tokens, accounts, grants, second factor: done. Token use from a new address, access to `internal` data, exports, scenario runs, alerts: not done (most of those features do not exist yet) |
| 29 audit page | Done as an endpoint and commands: `GET /auth/audit` (JSON or CSV), `python -m soca_fm.auth audit`, and the weekly digest as `python -m soca_fm.auth digest`. Sending the digest as a system alert is plan 11's, which owns the channel |
| 30 licence register | Done: `docs/LICENCES.md`, written by `python -m soca_fm.registry licences`, checked by a test. The page `/about/data` is for the web application (plan 15) |
| 31 `watch` sources | Done by tests: none is public, none is given in bulk |
| 32 letter to publishers | **Moved to plan 18 G** (before outside users are admitted) |
| 33 attribution | With every API answer (plan 08). Exports, reports and the map: with their plans |
| 34, 35, 37 data protection | `docs/DATA-PROTECTION.md` written as a **draft**; the deletion procedure is written, not rehearsed; the rule of five is not enforced by code (nothing to enforce it on yet) |
| 36 data-protection officer | **Moved to plan 18 G** (before outside users are admitted) |
| 38 availability | **Moved to plan 18 G** (before outside users are admitted) |
| 39 incident procedure | Done: `docs/INCIDENT.md` |

**Not part of this plan any more** (owner, 2026-12-20): what concerns production, which does not exist yet. The reading of the two documents by the owner and by the data-protection officer, the review from outside, the edge, the host, the backups and the availability target are in plan 18 part G and are done before outside users are admitted. This plan is finished when the code and its tests are.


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

Decided by the owner on 2026-12-20 (D-033): people log in **with Google or with GitHub, by invitation only**. There are no passwords of our own for now, and no other provider (changed on 2026-12-21: passwords and groups, D-097). The first admin is the GitHub account `klemenkenda`.

5. **Schema** (one migration after 0008):
   - `user_identity (user_id → app_user, provider CHECK IN ('google','github'), subject, login_hint, email, email_verified, linked_at, last_login)`, unique on `(provider, subject)`. `subject` is the provider's permanent id (Google `sub`, GitHub numeric `id`), never the e-mail or the user name: both can change hands. Drop `app_user.oidc_sub`; `password_hash` stays, unused.
   - `invitation (token_hash PRIMARY KEY, user_id, created_by, created_at, expires_at, used_at)`.
   - `user_session (id_hash PRIMARY KEY, user_id, identity_id, created_at, last_seen, expires_at, ip, user_agent)`.
   - `login_state (state_hash PRIMARY KEY, provider, verifier, nonce, next_path, invitation_hash, expires_at)`: a login in progress, ten minutes.
   - `source_grant (org, user_id, source_id, access_class)`, one of `org` and `user_id` set (the word `grant` is reserved in SQL); `access_class` says up to which class of that source.
   - `api_token`: add `token_id`, `created_at`, `revoked_at`, `last_ip`. `app_user`: add `data_class` (the ceiling for things that belong to no source), `totp_secret`, `last_login`, `created_by`.
   - All of them in `store/grants.py` `PRIVATE`, so the read-only role sees none.
6. **Providers** behind one small interface (`authorize_url`, `exchange(code) → subject, login_hint, email, email_verified`), written on `requests`, without a new dependency. Google is OpenID Connect: the ID token comes straight from Google's token endpoint over TLS, so issuer, audience, expiry and nonce are checked and the signature is not (D-033). GitHub is plain OAuth2: exchange the code, then read `/user`; scope `read:user` only. Both flows carry `state` bound to the browser and PKCE, and exact redirect addresses. Client ids and secrets live in `configs/secrets.env`; a provider without them is switched off and its button is not shown. A third provider later (the institute's or the state's identity provider: *find out what the first user institutions use*) is one more implementation. Keep the session layer independent of how the user was authenticated.
7. **Invitation only.** A login whose `(provider, subject)` is not in `user_identity` is refused, with the same message for every cause, and written to the audit log; it never creates an account. An admin creates the account (named person, institution, role) and gets a one-time link: 32 random bytes, stored as SHA-256, valid 7 days, shown once. The invited person opens it and logs in with Google or GitHub; that identity is then bound to the account and the invitation is spent. Identities are never linked by matching e-mail addresses. A second identity is added only from a logged-in session.
8. **The first admin.** `python -m soca_fm.auth bootstrap-admin --github klemenkenda` asks GitHub's public API for the numeric id of that user name and writes the account (role `admin`) and its identity. It refuses when an enabled admin already exists. Run once at deployment by the owner; there is no other way in without an invitation. The user name is in the repository; the id it resolves to is what counts afterwards.
9. Second factor: TOTP required for roles `operator` and `admin`, whichever provider was used (we cannot see whether the Google or GitHub account has one). Part 2.
10. Sessions: opaque random id in a cookie (`Secure`, `HttpOnly`, `SameSite=Lax`), server-side `session` table with expiry (12 h idle, 7 days absolute), a new id at every login. CSRF: `SameSite` plus a custom header required on state-changing requests. Disabling an account ends its sessions.
11. API tokens for scripts and other systems: random 32 bytes, shown once, stored as SHA-256, scoped (`read`, `read:restricted`, `write:scenarios`, `ops`), expiring, revocable; `last_used` recorded. A token never has more rights than its user has now.
12. Limits: at most 10 attempts per minute per IP on the login callbacks and on the invitation link.
13. Account life cycle: created by an admin, tied to a named person and institution, reviewed every 6 months (a report lists accounts unused for 90 days).

Not now: Facebook, self-registration. Passwords of our own came on 2026-12-21 (D-097).

## C. Authorisation

14. Roles: `viewer` (public + restricted data of their institution's grant), `analyst` (+ scenarios, dashboards editing, exports), `operator` (+ acknowledge alerts, operations pages), `admin` (+ users, invitations, rules, subscriptions). There is no role above `admin`.
15. Data classes: `public`, `restricted`, `internal` on `source`, `series`, `entity`, `event`, `scenario`, `dashboard`. **A role says what one may do, a grant what one may see.** Rows that belong to a source (series, events) are visible with a grant on that source, to the person or the institution, up to the grant's class. Rows that belong to no source (entities, relations, scenarios, dashboards) are visible up to the person's `data_class`. An admin sees everything. A new account has no grants and `data_class = 'public'`.
16. Enforcement in one place: `auth/access.py` holds `Access` (allowed classes, allowed sources, role, scopes) and builds it for a user, a token or nobody (`Access.anonymous()`: public only). Every `store` query function that returns classed data takes it as a required argument and filters in SQL. `api/deps.py` (plan 08) only chooses which `Access` a request gets.
17. A test walks the router table and fails for any endpoint returning classed data whose handler does not pass `Access`. Part 2.
18. Derived data inherits the most restrictive class of its inputs (indicators, scenario results, exports, tiles: restricted layers get their own tile endpoints, never mixed into public tiles).
19. Identifier probing: unknown and forbidden ids both return 404.
20. Row-level security in PostgreSQL as a second wall for the read-only role used by Grafana and analysts: policies on `obs`/`series` joining `access_class`. (Optional; do it if analysts get direct database access.)

## D. Hardening

21. Edge (Caddy): TLS 1.2+, HSTS, security headers, a strict Content-Security-Policy (self only; no inline scripts), request size limits, per-IP rate limits, access log. Port 80 redirects.
22. API: input validation by Pydantic; query timeouts; response size caps; no stack traces; dependency pinning with hashes (`uv lock`); `pip-audit` and `npm audit` in CI; Dependabot or Renovate.
23. Ingest: parse XML with `defusedxml`; cap response sizes and decompressed sizes; never `pickle.load` anything from `data/` (remove the remaining pickles with plan 06); never execute or `eval` provider content; treat file names from providers as untrusted (the `out_path` sanitiser exists; keep using it).
24. Secrets: stay in `configs/secrets.env` with file permissions limited to the service account (check ACLs on sentinel); move TLS keys out of `data/` (Caddy manages its own store); rotate provider credentials that were ever copied between projects (the secrets file notes they were copied from another project's `.env`); never log secrets (the redaction tests exist; extend them to the API log).
25. Host: database and Grafana on localhost only; firewall allows 80/443 only; automatic security updates with a planned window; the service account is not an administrator.
26. Backups (plan 01) contain restricted data and keys: restrict the backup folders; encrypt the off-machine copy (`age` or 7-Zip AES with a key kept by the owner).
27. Agents and people: the rules of plan 00 §1; additionally no agent session gets production admin credentials for the app, and destructive database statements on production need the owner present.

## E. Audit

28. `audit_log` rows for: login success and failure, token creation and use from a new IP, access to `internal` data, exports, scenario runs, alert acknowledgement, changes to users, roles, rules, subscriptions, dashboards. No request bodies with personal data. Retain 2 years.
29. An admin page lists recent audit events and can export them. A weekly digest of unusual activity (many 404s on ids, exports above a size) goes to the team as a system alert.

## F. Licences and attribution

30. A licence register generated from `source`: licence, link, attribution text, what is allowed (show on the site, give through the API, redistribute in bulk, commercial use), and the open question if any. Page `/about/data` renders it in both languages.
31. Until settled, sources with `watch` set are at most `restricted` and are excluded from bulk download endpoints. Current list to settle (from D-021, D-025, D-026): ELES, Borzen, NIB, NAP feeds (granted for our use: check the permission's wording on redistribution), goriva.si, SPIN (URSZR), DEM, the 2014 and 2019–20 crawled feeds, ENTSO-E beyond its free re-use list, JAO; non-commercial only: E-OBS, free Open-Meteo; share-alike: OpenHolidays, OpenStreetMap.
32. A template letter (Slovenian) asking a publisher for written terms: what we collect, how we show it, who can access it, the attribution we will print. Track requests and answers in a table in the private notes; record outcomes as decisions.
33. The API returns attribution with data (plan 08); exports and reports print it; the map shows it for visible layers.

## G. Personal data

34. Write `docs/DATA-PROTECTION.md`: which datasets can relate to people (smart-meter loads per connection point; 112 incidents; accident records; any free text from feeds), the rule applied to each (pseudonymous numbering with the mapping kept offline; coarse positions; no free text; no medical positions; aggregation thresholds for small counts), who decided, and the retention period.
35. Aggregation rule for public views: no statistic about fewer than 5 units (meters, incidents with personal context) in a cell.
36. Ask the institute's data-protection officer to read the document before any outside user is admitted; record the outcome. Agreements with data providers (Elektro Primorska for the meter data) are attached there, not in the repository.
37. A deletion procedure: how a dataset is removed from bronze, store, lake, backups and derived products when a provider withdraws permission. Test it once on a small source in a scratch copy.

## H. Availability

38. State a target (suggest 99.5 % monthly for the app during phase 5, with planned windows announced) and measure it with an outside probe (plan 18). During a crisis the read path must survive load: static shell and cached `latest`/`alerts` responses served by Caddy even when the API is slow.
39. A one-page incident procedure: who is called, how to put the site in read-only or public-off mode, how to revoke all sessions and tokens, how to restore.

## Acceptance checks

- [x] A Google or GitHub login that is not bound to an account is refused, creates no row in `app_user` and leaves a row in `audit_log`; an invitation works once and not after it expires; `bootstrap-admin` refuses when an admin exists (part 1). (By tests that play the providers; a login against the real ones is plan 18 G.)
- [x] Threat model and data-protection documents exist. (That they are read by the owner and the data-protection officer: plan 18 G.)
- [x] The authorisation walk test (step 17) is in CI and fails when a handler forgets `Access` (tried: with the filter taken out of the events query, three tests fail).
- [x] An account with role `viewer` and no grants sees no restricted series, event, tile or export; verified by an automated test that calls every GET endpoint with fixture ids of each class. (Tiles and exports do not exist yet; a new GET endpoint is walked without being named.)
- [x] `pip-audit` clean in CI. (`npm audit`: with plan 15, there is no JavaScript yet. Lock files with hashes: with the image of plan 18.)
- [x] Nothing a provider or a changed file in `data/` sends can run code: XML through `ingest/xmlsafe.py`, the two cache files through `dashboard/plainpickle.py`, both kept so by tests. (The caches themselves go with the old dashboard, plan 15.)
- [x] The licence page lists every source; no `watch` source is `public`. (The register is `docs/LICENCES.md`; the page comes with plan 15.)
- External review: moved to plan 18 G.

## Pitfalls

- Access checks added per endpoint by hand get forgotten. The single `Access` argument and the walk test are the design; do not bypass them for "internal" endpoints.
- Caching and access control: cache keys must include the access set (plan 08 step 8), and Caddy must not cache `private` responses.
- Tiles are easy to overlook: a restricted layer in a public tile leaks everything.
- A public repository plus detailed operations documentation is a map for an attacker. Keep host specifics out.
- Never key an account on an e-mail address or a user name from a provider. GitHub user names can be released and taken by someone else; e-mail addresses may be unverified.
- The address a login returns to must be a path of our own site; an open redirect in the login flow hands sessions to others.

## Out of scope

Certification (ISO 27001 and similar). Classified data: the system is for public and restricted unclassified data only; say so on the about page.
