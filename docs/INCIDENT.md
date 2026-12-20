# When access may have been abused

*One page (plan 17 step 39). For collection or machine failures see DEPLOYMENT.md §8. Names, telephone numbers and addresses are kept with the owner, not here.*

Use this when an account, a token, an invitation, a provider credential or the machine itself may be in the wrong hands, or when data was shown to somebody who should not have seen it.

## 1. First ten minutes

On the machine that runs the API, in the checkout, with `python` short for `.venv\Scripts\python.exe -X utf8`:

| To | Run |
|---|---|
| Cut every login and every script off, now | `python -m soca_fm.auth logout-all` |
| Switch one account off (its sessions end, its tokens stop) | `python -m soca_fm.auth user set <login> --disable` |
| Take a source away from a person or an institution | `python -m soca_fm.auth revoke <source> (--user <login> \| --org "...")` |
| Make a person set the second factor up again (a lost or stolen phone) | `python -m soca_fm.auth user set <login> --reset-second-factor` |
| See what happened lately | `python -m soca_fm.auth audit -n 200`, or `--action login.` for logins and refusals |
| See who can log in and how | `python -m soca_fm.auth user list` |

`logout-all` harms nobody: people log in again, scripts need a new token. Use it first and think afterwards.

Collection does not depend on any of this. Do not stop the pollers because of a problem with logins.

## 2. Then

1. **Tell the owner.** The owner decides who else is told.
2. **Write down the time** you noticed and what you saw, before changing more.
3. **If a provider credential may have leaked** (the secrets file, a backup, a log): change it at the provider and in the secrets file. A credential that cannot be replaced quickly is named in the owner's private notes.
4. **If the login clients' secrets may have leaked**: make new client secrets at Google and GitHub, put them into the secrets file, run `logout-all`.
5. **If the machine may be taken over**: take the public site off (stop the API service through the scheduler; the site then shows what the edge has cached, or nothing). Do not restore onto the same machine before it is rebuilt.
6. **If an admin's account at the provider is lost**: switch the account off in the database as the owner role, then `python -m soca_fm.auth bootstrap-admin --github <user name>` (DEPLOYMENT.md §3.10).

## 3. Putting the site into a quieter mode

| Mode | How | Effect |
|---|---|---|
| Nobody logged in | `logout-all`, then remove the two client ids from the secrets file | Public data stays; nobody can log in until the ids are back |
| Public off | Stop the API service through the scheduler | Nothing is served; collection, loading and alerts go on |

A read-only mode is not needed: outside the `/auth` endpoints the API changes nothing.

## 4. Afterwards

- Read the audit log for the period: who logged in from where, which tokens were used from new addresses, which accounts and grants changed. Export: `GET /api/v1/auth/audit?format=csv` as an admin.
- If personal data was shown to somebody who should not have seen it, the data-protection officer is told by the owner; the law sets a deadline of 72 hours for telling the authority where that is required.
- Write what happened and what was changed as a decision in `docs/DECISIONS.md`, without detail that would help the next attacker.
- Review the threat model (`docs/THREAT-MODEL.md`).
