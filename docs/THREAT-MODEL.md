# Threat model

*Written 2026-12-20 with part 1 of [plan 17](../plan/17-security-governance.md). Reviewed at every phase gate. Next review: the phase 1 gate.*

This repository is public. This document names classes of weakness and the controls against them. Addresses, account names, network ranges and open findings of the running machines are kept outside the repository, with the owner.

The system holds public and restricted unclassified data only. It is not for classified data.

## 1. What is worth protecting

| # | Asset | Why it matters |
|---|---|---|
| A1 | The collected data | Several feeds publish only the present. A lost poll or a lost archive cannot be fetched again |
| A2 | Credentials to providers | Some permissions are tied to one account and took months to get. A leaked one may be withdrawn |
| A3 | Restricted and internal data | Smart-meter loads, detail of emergency calls, dependencies between infrastructure, data under unsettled licences. Showing it breaks an agreement or the law |
| A4 | The alert channel | A false alarm sent in the system's name, or a real one suppressed, costs trust that does not come back |
| A5 | Accounts and sessions | An account of an operator or admin reaches A3 and A4 |
| A6 | Availability in a crisis | The system is needed most when many people look at once and when the network is poor |
| A7 | Integrity of what is shown | A wrong value, a wrong position or a forecast presented as a measurement leads to a wrong decision |

## 2. Who, and how

State of each control: **have** (in the code or on the machines today), **part 1** (this pull request: the library exists, nothing serves it yet), **planned** (with the plan that delivers it).

### T1 Anonymous user of the internet

| Path | Control | State |
|---|---|---|
| Reading restricted data through the API | Every query for classed data takes an `Access` and filters in SQL; anonymous is public only | part 1 (the object and its rule); planned 08 (every endpoint), 17 step 17 (a test that fails when an endpoint forgets) |
| Probing identifiers to learn what exists | Unknown and forbidden identifiers give the same answer | planned 08 |
| Restricted layers inside public map tiles | Restricted layers get their own tile endpoints | planned 08, 12, 15 |
| Operations pages of the old site (processes, logs, which credentials are set) | Token or network list | have (plan 03) |
| Getting an account | No self-registration. An account exists only when an admin made it for a named person | part 1 |
| Guessing a session, token or invitation | 256 random bits each; only the SHA-256 is stored; limits per address on the login paths | part 1 (values, limiter); planned 08 (limiter wired in) |
| Scraping and overload | Limits per address, caching at the edge, cached answers for the present state | planned 08, 17 step 21 |
| Malformed requests | Typed validation, parameters only in SQL, query timeouts, caps on answer size | have (parameters only, in `store`); planned 08 |

### T2 A person with an account who reaches beyond their role

| Path | Control | State |
|---|---|---|
| Seeing data of another institution | A role says what one may do, a grant what one may see. Grants are per source, to a person or an institution. A new account has none | part 1 |
| Raising one's own role or grants | Only an admin changes accounts and grants; checked in the library, not only in the handler; every change is in the audit log | part 1 |
| A token that outlives a demotion | A token never gives more than its owner may do at the moment of use; disabling an account stops its sessions and tokens at once | part 1 |
| A stolen or shared API token | Scopes, an end date, revocation, a record of use from a new address | part 1 |
| Acting through another site in the user's browser (CSRF) | `SameSite=Lax` cookie and a required custom header on requests that change state | part 1 (the check); planned 08 (applied) |
| Script injection that steals a session (XSS) | `HttpOnly` cookie with the `__Host-` prefix; a strict content security policy without inline scripts | part 1 (cookie); planned 15, 17 step 21 |
| Derived data that leaks its inputs | Derived values, exports and tiles take the most restrictive class of their inputs | planned 13, 14, 16 |
| Small counts that identify people | No public statistic over fewer than 5 units | planned 17 G |

### T3 Somebody who takes over a login

| Path | Control | State |
|---|---|---|
| Taking over the person's Google or GitHub account | We depend on the provider here. Second factor of our own (TOTP) for `operator` and `admin`, optional since D-115: without one, the provider's account or the password alone opens the role; sessions end after 12 idle hours and after 7 days | part 2 (`auth/totp.py`; not yet tried with a real app); part 1 (session limits) |
| Guessing a password, or trying ones leaked elsewhere | At least 10 characters and not a common one; ten tries a minute per address and ten in a quarter of an hour per account; the same answer and the same work for a name that does not exist; a second factor for `operator` and `admin`. Passwords are not checked against lists of leaked ones | D-097 (`auth/passwords.py`) |
| Reading passwords from a copy of the database | Salted scrypt, 32 MB for one guess | D-097 |
| Taking a released GitHub user name, or an e-mail address | Accounts are bound to the provider's permanent id, never to a name or address; identities are never linked by e-mail | part 1 |
| Intercepting or forging the provider's answer | `state` bound to the browser by a cookie, single use, 10 minutes; PKCE; nonce; exact return addresses; issuer, audience and expiry checked | part 1 |
| Stealing an invitation link | Works once, for 7 days, for one account; a new invitation cancels the old; the admin sees who is bound to the account. A link sent over an insecure channel can still be used by whoever reads it first: send it to the person directly | part 1 |
| Sending the user elsewhere after login | Only paths of our own site are accepted as the place to return to | part 1 |
| Reading sessions or tokens from a copy of the database | Only hashes are stored. Backups still hold restricted data and must be protected | part 1; planned 17 step 26 |

### T4 A provider's feed that is wrong or hostile

| Path | Control | State |
|---|---|---|
| XML entity expansion, archive bombs, oversized answers | `defusedxml`; caps on size before and after unpacking | part 2: `ingest/xmlsafe.py`, `ingest/limits.py` (unpacking stops at a limit); tests forbid the standard parser. The size of a plain answer is bounded by time only |
| Content that is executed or unpickled | No `eval` of provider content; no pickle read from the data folder | have, except the old series store, which goes with plan 06 F |
| File names chosen by the provider | The path sanitiser of the ingest layer | have |
| Wrong values that look right | Flags kept, valid ranges, data-quality rules; alerts name their evidence | have (flags, ranges); planned 11 |
| A false official warning | Official warnings are shown as the provider's, with their source; our own alerts go outside the team only after back-tests | planned 10, 11 |

### T5 A compromised dependency or build

| Path | Control | State |
|---|---|---|
| A malicious or vulnerable package | Lock file with hashes; audit in CI; automatic update proposals. The login code adds no dependency: it uses the HTTP client and database driver already there | planned 17 step 22 |
| A changed workflow or a leaked CI secret | CI has read-only permission and holds no secrets | have |

### T6 Loss or takeover of the host

| Path | Control | State |
|---|---|---|
| Disk or machine lost | Daily backup, off-machine copy, restore rehearsed; second collector for the feeds that cannot be fetched again | have (plan 01) |
| Backups read by somebody else | Restricted folders; the off-machine copy encrypted | planned 17 step 26 |
| Secrets file read | Permissions limited to the service account; credentials copied between projects rotated; secrets never logged | have (redaction, tested); planned 17 step 24 |
| Services reachable that should not be | Database and internal dashboards on the machine's own address only; the firewall lets the web ports through and nothing else | have (database); planned 18 |
| The interim host is a workstation | A production host is chosen and moved to before outside users are admitted | planned 18 |

### T7 A mistake by an operator or an agent session

| Path | Control | State |
|---|---|---|
| Stopping collection, deleting raw data, switching the live checkout | The rules of plan 00 §1; unmerged code runs from a separate worktree | have |
| Secrets or host detail committed to the public repository | A test scans for settings in code; reviews read the diff for this alone | have |
| A destructive statement on the production database | The application role has no DDL; the owner is present for destructive statements; agent sessions get no admin account of the application | have (roles); planned 17 step 27 |
| Locking everybody out | The last enabled admin cannot be disabled or demoted; the first admin can be written again from the command line when none is left | part 1 |
| An incident with no way to cut access | One command ends every session and revokes every token | part 1 (`python -m soca_fm.auth logout-all`); planned 17 step 39 (the procedure) |

## 3. Accepted for now

- **The key of the second factor is stored unencrypted** in a table the read-only role cannot read. Who reads that table holds the database, and with it what the second factor guards; a stolen dump of the database would give the keys away, so dumps that leave the machine are to be encrypted (step 26).
- **No recovery codes.** A lost phone needs an admin or the command line.
- **A machine without `defusedxml` parses XML with the standard parser** and warns, rather than stop collecting (D-039).
- **Google's ID token is not checked by signature.** It reaches us directly from Google's token endpoint over TLS in exchange for a code and our client secret; OpenID Connect allows the TLS check to stand in for the signature in exactly this case. If tokens are ever accepted from anywhere else, the signature check becomes necessary.
- **Limits per address are kept in the memory of one process.** Enough for one API process; they need a shared store when there is more than one.
- **Nobody outside the team has reviewed this.** An independent human review is required before the phase 5 gate (plan 18 part G).

## 4. Open questions for the owner

1. What is public and what needs a login (PLAN.md O-4). Part 1 assumes the recommendation there; the classes are data in the registry and can change without code.
2. Who besides the owner becomes an admin. One admin is a single point of failure for invitations and for the incident procedure.
3. Whether an institution's own identity provider must be supported for the first outside users. The provider interface allows a third implementation.
