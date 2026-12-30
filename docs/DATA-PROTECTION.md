# Data protection

*Draft of 2026-12-20, written with [plan 17](../plan/17-security-governance.md) part G. **A working draft.** The owner and the institute's data-protection officer read it before outside users are admitted (plan 18 part G); the outcome is then recorded in §7.*

This document says which data in the system can relate to people, what rule is applied to each, and how a data set is removed. Agreements with data providers are kept with the owner, not in this repository.

The system holds public and restricted unclassified data. It is not meant to hold personal data; where a source carries some, it is reduced at import as described here.

## 1. Data sets that can relate to people

| Data | Where it comes from | What could identify a person | Rule applied | Class |
|---|---|---|---|---|
| Smart-meter loads 2016–2017 and feeder loads 2011–2015 (`sunseed`) | Elektro Primorska, from the SUNSEED project archive (D-022) | The original node names hold customer names and meter serials; a household's load curve shows when people are at home | Series carry a neutral number, the transformer station or area, and the type of connection. The mapping to the original names is kept outside the data folder that is served, on the collecting machine only. Positions are at settlement level and marked approximate; they are never refined | `internal` |
| Emergency interventions (`sos112`) | Public report and public map of the 112 system (D-025) | The live list has a text per incident that can describe identifiable people; an exact place and time can point at a household | The text is not stored. Places are rounded to about 1 km. For help to ill people no place is kept. Where only the report, some days later, calls an incident that, its row of the live list then loses the place and the name; until then nobody can know it, and the connector's own file keeps the rounded point | `restricted` |
| Road accidents (`police_accidents`) | Police open data | Records of single accidents carry age, sex and role of the people involved | Only daily counts are imported, no single records | `public` |
| Property sales (`gurs_etn`) | Public register of GURS, without the parties (D-159) | A deal has an address and a price, which can point to a person | Only counts and medians from at least 5 sales, per municipality, are imported, and from 1 to 4 sales no number; the deals stay in the raw files and reach neither the database nor the repository | `public` |
| Building permits (`pis_permits`) | Public register of acts in construction, without the applicants (D-184) | The point or the case number of an act leads to a plot and so to its owner | Kept of an act: its kind, its municipality and three dates; not its number, identifier, authority or point; acts of inspectors are not read; the file itself is not stored. Served: counts, for municipalities by year and none for 1 to 4, and medians from at least 5 | `restricted` |
| Drinking water (`drinking_water`) | Open tables of the national monitoring (D-186) | Most samples are taken in homes, and the tables give address, name of the point, position and notes | Read in memory only and never stored, also not the number of the sample. Kept: supply area, its number of users, day, parameter, value. Areas with fewer than 50 users count for the country only. Originals are not stored. An area on the map stands at the settlement or municipality it serves (D-197) | `restricted` |
| Free text in any feed (road events, warnings) | Providers | A text written by an operator may name a person or a vehicle | Texts of official warnings and road events are shown as published. No other free text is stored | as the source |
| Accounts of users | Entered by an admin; the login provider | Name, institution, optionally an e-mail address; a salted hash of the password where the person has one; the provider's id of the Google or GitHub account, and the name or address that account shows; the address the session came from | See §2 | never served; private tables |

Legacy crawls of 2014 and 2019–2020 (`atena`, D-026) hold street lighting and environmental sensors of public bodies. No personal data was found in them; they are `internal` because their licences were never settled.

## 2. Accounts and what the system records about users

- An account exists only when an admin made it for a named person of a named institution. Nobody registers themselves.
- From Google the system asks for the account id and the e-mail address (scope `openid email`); from GitHub the account id and the user name (scope `read:user`). Nothing else is read, and no access to the person's data at the provider is kept: the provider's token is used once and thrown away.
- A refused login leaves the provider's name and the provider's id of the account in the audit log, no name and no address.
- Sessions record the address and the browser's name of the login. They are deleted when they end.
- The audit log records who logged in, who was invited, which tokens were made and revoked, and every change of accounts and grants. It does not record request bodies. **Proposed retention: two years**, then deletion.
- Secrets (passwords, session ids, API tokens, invitations) are stored only as hashes.
- The assistant for problems (D-203) records which operator asked and which one judged an answer, with their note of what the cause really was (at most 300 characters; the page asks for no names of people and no values). Who it was is deleted after 90 days, the assessment with the note after a year, the past cases, which hold no words of people, after two years. The audit log notes that somebody judged, not the note.
- The helper on the pages (D-205) stores what a person asked and what it answered for 7 days; only that person can read it in the application, and can delete all of it at once. Of a question then only its time, model, length, cost and outcome stay for a year, for 7 days with who asked, because of the limit of questions a day. A trial of the helper (made-up askers, our own questions) keeps its whole answers over closed data in a file on the machine where it ran, readable by that account only, in no backup, for 7 days, so that somebody with the rights can check the values.
- The read-only database role, used by internal dashboards and analysts, cannot read accounts, identities, sessions, invitations, tokens or grants.
- A person can ask an admin what is stored about them and to have the account removed. Removing an account removes its identities, sessions, tokens and grants; its rows in the audit log stay, with the account's number only.

## 3. Rules for everything that is shown

1. **No statistic about fewer than 5 units** in a cell of a public view, where a unit can relate to a person (meters, incidents with personal context). A cell with fewer is shown as empty, not as a small number.
2. **Coarse positions stay coarse.** A position that was rounded or marked approximate at import is never refined later, also not by joining it with another source.
3. **Derived data takes the most restrictive class of its inputs**: an indicator, a forecast, a scenario result, an export or a map tile made from restricted data is restricted.
4. **No free text from people** is stored unless a decision in `docs/DECISIONS.md` says so for that source.
5. **Pseudonyms are not reversible from what is served.** The mapping is kept apart and is not in the backups that leave the machine unless they are encrypted.

Rules 1 and 3 are not yet enforced by code: there are no public statistics over internal data and no derived indicators yet. They bind plans 13, 14 and 16.

## 4. Who may see what

Data that is not public is opened per source, to a named person or to an institution, by an admin (`source_grant`; DEPLOYMENT.md §3.10). `internal` data needs a grant that says so. A newly invited person sees what the public sees. Tests in CI call every endpoint as a person without grants and as nobody, and fail if anything hidden is returned.

**A source for admins only** (D-202, `soca_fm/admins_only.py`) cannot be opened by a grant, and one written past that rule opens nothing. No token shows it, an admin's neither, so it does not reach an assistant. It is in no total; operators do not find it on their pages, and a mail of the scheduler says only that such a source has a problem.

A person may let an assistant (Claude and similar) read with an API token of theirs, at `/mcp` (D-185). It gets what the person may see, and what it gets reaches the provider of the assistant: with the scope `read:restricted` also restricted and internal data. The owner allowed this on 2026-12-23. Whether the terms of each provider of data do is not settled (§6).

**The assistant for problems (D-203)** sends, when an operator asks, when the scheduler mails about critical problems, and when the team is mailed about an alert of our own system or data, by the owner's consent of 2026-12-23: names of jobs and sources, times, counts, states, cleaned error texts, and operators' notes on what a cause really was. It is also tried on past problems by itself. It goes to OpenRouter and to the provider of the chosen model there, and only to providers that keep nothing and do not train on it. Of alerts it gets the rule, the level, the source, times and counts, never a place, a value or the text of the alert; hazards are not assessed. Of sources that are not public only the kind of an error is sent, never a text or a value, and an operator's note about them goes without digits. Names and logins of our accounts, e-mail addresses, addresses of machines, paths and secrets are taken out of every text first; a name of somebody without an account cannot be recognised by a program, which is why the page asks for none. Operators see exactly what was sent. Anything beyond this list needs a new consent.

**The helper on the pages (D-205)** sends to OpenRouter and to the provider of the chosen model there, **by the owner's consent of 24 December 2026 to exactly this list**, for each question of a person who is logged in: the question itself, cleaned of names and logins of our accounts, addresses and secrets; up to three questions before it, with their answers where these rested on public data only when they were given (if a source is closed after that, such an answer can still go along with a next question, for at most the 7 days it is kept); the page it was asked on; names of pages, public dashboards, sources and public places, and of what is measured there (a public series, such as "Discharge, Station 1"); and results computed from public data. Everything that the person may see can be asked about (D-209), but of data that is not public only the name of the source, what is measured and which results there are goes out, never a value or the name of a place: the model writes place holders and our server puts the values in; that a place fits the words of a search is told with a made-up number, without its name; the model gets no name, position or distance of a closed place; roughly the area can become known: that a place that is not public lies around a public one is told for 25 km or more, never for less, that something closed is measured on a river only as "on it or within 25 km of it", and closed events within a municipality only as the types that there are in the whole country; alerts are told one by one only when anybody can see them and the person has no further rights, else only as names of results, as is all about missing data; what is closed at a public place is told as being there; a public series at a place that is not public goes without the name of the place; of a source for admins only nothing. Who asks is not sent. A public series goes with its number, which stands in its public address on the site. A series that is not public gets a made-up number that counts only within one question; its real number stays here. Anything beyond this needs a new consent. It goes the same way as above, only to providers that keep nothing. A person can type anything into a question, also a name; the page says that a language model reads it and that no personal data belong there. The person can read exactly what left.

## 5. Removing a data set

When a provider withdraws permission, or a data set turns out to hold what it should not:

1. Stop the connector: remove its service from the scheduler, so that nothing is fetched again.
2. Set the source to `internal` in the registry at once. That hides it from everybody but admins while the rest is done.
3. Delete from the store: observations, forecasts and events of the source's series, then the series, the entities that only that source had, and the grants.
4. Delete the lake files of the source and rebuild nothing from them.
5. Delete the raw files of the source. This is the one case in which raw files are deleted; it needs the owner present.
6. Delete what was derived: indicators, exports and scenario results that used the source; caches empty themselves within an hour.
7. Backups: note the date. The local mirror drops the files at its next run; the off-machine copy and database dumps made before that date are deleted or left to expire, as agreed with the provider.
8. Record what was removed, when and why as a decision, and tell the provider.

**A source for admins only** has one command for steps 3 to 5: `python -m soca_fm.registry remove <source>` shows what there is, and with `--yes` deletes it once the job is paused. Its files are never copied to the backup. **The dumps of the database are not reached:** they hold its events up to 14 days on the main machine and up to four weeks on the backup machine. So a provider can be promised that the data are deleted at once from the running system, and from the dumps within four weeks.

**This procedure has not been rehearsed.** Plan 17 step 37 asks for one trial on a small source in a scratch copy.

## 6. Open, for the owner

1. **Who decided each rule in §1.** D-022 and D-025 record the owner's choices; the data-protection officer has not been asked.
2. **Retention**: two years for the audit log is the plan's proposal. For the smart-meter data and the 112 data no period was ever set.
3. **Legal basis and agreement for the smart-meter data.** D-022 records that Elektro Primorska owns it and that terms for redistribution are open. Until they are settled it stays `internal`.
4. **Whether the e-mail address from Google needs to be kept at all.** It is used for nothing but showing an admin which account a person linked.
5. **A contact** to name on the site's "about" page for questions about personal data.

## 7. Reviews

| Date | Who | Outcome |
|---|---|---|
| | Owner | |
| | Data-protection officer of the institute | |
