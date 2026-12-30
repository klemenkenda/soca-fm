"""Provenance of the corpus (D-021) → data/provenance/ and docs/PROVENANCE.md.

Two kinds of provenance are kept:

* **Static, per source**: the ``PROVENANCE`` dict in every source module
  (publisher, landing page, endpoints, licence and where it is stated,
  attribution text, citations/DOIs, date the links were checked).
* **Retrieval records, per file**: written automatically by
  ``common.record_retrieval`` while downloading (UTC time, redacted requests,
  SHA-256, rows and span, code commit, command line) into
  ``data/provenance/<source>/retrievals-*.jsonl``.

This command adds what the downloaders cannot record themselves:

``--backfill``     Files downloaded before retrieval records existed: reconstruct
                   one record per file from its creation and modification times,
                   with SHA-256 and MD5 (``backfill-<host>.jsonl``, rewritten on
                   every run; ``--no-hash`` skips checksums).
``--published``    Re-read every published dataset's repository record (DOI,
                   version, creators, licence, file checksums), compare the local
                   copies' MD5 with the repository's, flag newer versions, and
                   write ``provenance/published/records/<key>.json``.
``--check-links``  Request every link in the registries; result in
                   ``provenance/_links/check-<date>.json``.
``--report``       Write docs/PROVENANCE.md from all of the above.

Typical: ``python -m soca_fm.ingest provenance --backfill --published --check-links --report``
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import socket
from pathlib import Path

from .common import DATA_DIR, PROJECT_ROOT, PROVENANCE_DIR, RAW_DIR, get_session, provenance_file, utcnow_iso

NAME = "provenance"
DOMAIN = "meta"
DESCRIPTION = "Provenance: backfill retrieval records, verify published datasets and links, write docs/PROVENANCE.md"
AUTH = None
log = logging.getLogger(__name__)

REQUIRED = ("publisher", "landing", "endpoints", "licence", "licence_url", "attribution", "checked")
ADDRESSES = ("landing", "endpoints", "licence_url")  # may be empty only where "unnamed" says why
SKIP_DIRS = {"_quarantine"}


def add_arguments(p):
    p.add_argument("--backfill", action="store_true", help="reconstruct records for existing files")
    p.add_argument("--no-hash", action="store_true", help="backfill without SHA-256/MD5 (fast)")
    p.add_argument("--published", action="store_true", help="re-read repository records of published datasets")
    p.add_argument("--check-links", action="store_true", help="request every registry link")
    p.add_argument("--report", action="store_true", help="write docs/PROVENANCE.md")
    p.add_argument("--sources", default=None, help="comma list (default: all)")


def run(args):
    if not (args.backfill or args.published or args.check_links or args.report):
        args.report = True
    only = set(args.sources.split(",")) if args.sources else None
    if args.backfill:
        backfill(only, hash_files=not args.no_hash)
    if args.published:
        published_records()
    if args.check_links:
        check_links()
    if args.report:
        out = PROJECT_ROOT / "docs" / "PROVENANCE.md"
        out.parent.mkdir(exist_ok=True)
        out.write_text(report(), encoding="utf-8")
        print(f"wrote {out}")


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #
def sources() -> dict:
    """{source name: module} for every data source (meta commands excluded)."""
    from .cli import discover

    return {n: m for n, m in discover().items() if m.DOMAIN != "meta"}


def registry_problems() -> list[str]:
    """Missing or empty required PROVENANCE fields, one message each (empty = complete)."""
    out = []
    for name, m in sources().items():
        reg = getattr(m, "PROVENANCE", None)
        if not isinstance(reg, dict):
            out.append(f"{name}: no PROVENANCE dict")
            continue
        for k in REQUIRED:
            if not reg.get(k) and not (k in ADDRESSES and reg.get("unnamed")):
                out.append(f"{name}: PROVENANCE[{k!r}] missing")
        try:
            dt.date.fromisoformat(str(reg.get("checked")))
        except ValueError:
            out.append(f"{name}: PROVENANCE['checked'] is not an ISO date")
        if not isinstance(reg.get("watch", []), list) or not isinstance(reg.get("endpoints"), list):
            out.append(f"{name}: PROVENANCE['watch'] and ['endpoints'] must be lists")
    return out


# a URL, and whether a placeholder such as <code> follows it directly (then it is a template, not a link)
_URL = re.compile(r"(https?://[^\s,;)'\"<>]+)(<?)")
_DOI = re.compile(r"^https?://doi\.org/(10\..+)$")


def registry_links() -> dict[str, set[str]]:
    """{url: {sources}} for landing, docs, licence and every URL in attribution, citations, products, notes.
    Endpoints are API roots (often 4xx without parameters) and are not checked."""
    links: dict[str, set[str]] = {}

    def add(u, src):
        u = u.rstrip(".")
        if "<" in u or "{" in u:
            return
        links.setdefault(u, set()).add(src)

    for name, m in sources().items():
        reg = getattr(m, "PROVENANCE", {}) or {}
        for k in ("landing", "docs", "licence_url"):
            if reg.get(k):
                add(reg[k], name)
        texts = [reg.get("attribution", ""), reg.get("notes", "")] + list(reg.get("citations", []))
        prods = reg.get("products", {}) or {}
        for v in prods.values():
            texts += list(v.values()) if isinstance(v, dict) else [v]
        for t in texts:
            for u, placeholder in _URL.findall(str(t)):
                if not placeholder:
                    add(u, name)
    return links


# --------------------------------------------------------------------------- #
# Backfill from files on disk
# --------------------------------------------------------------------------- #
def _utc(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat(timespec="seconds")


def _born(st: os.stat_result) -> float:
    """Creation time where the OS keeps it (Windows, macOS), else the inode change time."""
    return getattr(st, "st_birthtime", None) or st.st_ctime


def _hashes(path: Path) -> tuple[str, str]:
    sha, md5 = hashlib.sha256(), hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            sha.update(chunk)
            md5.update(chunk)
    return sha.hexdigest(), md5.hexdigest()


def backfill(only: set[str] | None = None, hash_files: bool = True) -> None:
    """One reconstructed record per existing file in raw/<source>/ (rewritten on every run)."""
    host = socket.gethostname()
    for sdir in sorted(p for p in RAW_DIR.iterdir() if p.is_dir()):
        if only and sdir.name not in only:
            continue
        recs = []
        for f in sorted(sdir.rglob("*")):
            rel = f.relative_to(sdir)
            if not f.is_file() or f.name.endswith(".part") or SKIP_DIRS & set(rel.parts):
                continue
            st = f.stat()
            kind = (
                "empty"
                if rel.parts[0] == "_empty"
                else "metadata"
                if f.name.endswith(".jsonl") and len(rel.parts) == 1
                else "backfill"
            )
            rec = {
                "source": sdir.name,
                "chunk": rel.as_posix(),
                "kind": kind,
                "file": f.relative_to(DATA_DIR).as_posix(),
                "bytes": st.st_size,
                "first_written": _utc(_born(st)),
                "last_written": _utc(st.st_mtime),
                "basis": f"reconstructed from file times on {host} ({utcnow_iso()[:10]}); "
                "a file without a retrieval record was written by code that predates D-021",
            }
            if hash_files and kind == "backfill":
                rec["sha256"], rec["md5"] = _hashes(f)
            recs.append(rec)
        path = provenance_file(sdir.name, f"backfill-{host}")
        tmp = path.with_name(path.name + ".part")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
        tmp.replace(path)
        log.info("[provenance] %s: %d files backfilled", sdir.name, len(recs))


# --------------------------------------------------------------------------- #
# Published datasets: repository record + local checksum comparison
# --------------------------------------------------------------------------- #
def _backfill_md5(key: str) -> dict[str, dict]:
    """{file name: backfill record} for raw/published/files/<key>/ (MD5 already computed there)."""
    out = {}
    for f in (PROVENANCE_DIR / "published").glob("backfill-*.jsonl"):
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            parts = r["chunk"].split("/")
            if len(parts) == 3 and parts[0] == "files" and parts[1] == key:
                out[parts[2]] = r
    return out


def published_records() -> None:
    from . import published as pub

    sess = get_session()
    root = RAW_DIR / pub.NAME / "files"
    for key, ds in pub.DATASETS.items():
        d = root / key
        if not d.is_dir():
            continue
        try:
            meta, files = pub.repository_record(sess, ds)
        except Exception as e:
            log.error("[provenance] %s: repository record failed: %s", key, e)
            continue
        files = pub.select(files, ds)
        if meta.get("latest_url"):  # Zenodo: does a newer version of the record exist?
            try:
                r = sess.head(meta["latest_url"], allow_redirects=True, timeout=60)
                newest = r.url.rstrip("/").rsplit("/", 1)[-1]
                meta["newer_version_record"] = newest if newest.isdigit() and newest != str(ds["id"]) else None
            except Exception as e:
                log.warning("[provenance] %s: latest-version check failed: %s", key, e)
        known = _backfill_md5(key)
        local = {}
        for f in files:
            target = d / f["name"].replace("/", "_")
            if not target.is_file():
                local[f["name"]] = {"present": False}
                continue
            st = target.stat()
            b = known.get(target.name)
            md5 = b["md5"] if b and b.get("md5") and b.get("bytes") == st.st_size else _hashes(target)[1]
            local[f["name"]] = {
                "present": True,
                "bytes_local": st.st_size,
                "md5_local": md5,
                "md5_verified": (md5 == f["md5"]) if f.get("md5") else None,
                "retrieved_at": _utc(_born(st)),
                "retrieved_at_basis": "file creation time",
                "verified_at": utcnow_iso(),
            }
        pub.write_dataset_record(key, ds, meta, files, local)
        bad = [n for n, v in local.items() if v.get("md5_verified") is False]
        log.info(
            "[provenance] %s: %d files, %d md5 mismatches%s",
            key,
            len(files),
            len(bad),
            f", newer version {meta['newer_version_record']}" if meta.get("newer_version_record") else "",
        )


# --------------------------------------------------------------------------- #
# Link check
# --------------------------------------------------------------------------- #
def check_links() -> dict[str, dict]:
    """Request every registry link. DOIs are checked at the DOI registry (publishers such as Wiley
    answer scripts with 403); www.nib.si with the repaired certificate chain from nib_buoy."""
    sess = get_session(retries=2, backoff=1.0)
    sess.headers["User-Agent"] = "Mozilla/5.0 (compatible; soca-fm-ingest/0.1; provenance link check)"
    nib = None
    out = {}
    for url, srcs in sorted(registry_links().items()):
        try:
            doi = _DOI.match(url)
            if doi:
                r = sess.get(f"https://doi.org/api/handles/{doi.group(1)}", timeout=40)
                ok = r.status_code == 200 and r.json().get("responseCode") == 1
                out[url] = {"status": 200 if ok else 404, "checked_via": "doi.org handle API"}
            else:
                s = sess
                if "www.nib.si" in url:
                    if nib is None:
                        from .nib_buoy import _session as nib_session

                        nib = nib_session()
                    s = nib
                r = s.get(url, timeout=40, stream=True)
                out[url] = {"status": r.status_code, "final_url": r.url if r.url != url else None}
                r.close()
        except Exception as e:
            out[url] = {"status": None, "error": type(e).__name__}
        out[url]["sources"] = sorted(srcs)
    path = PROVENANCE_DIR / "_links" / f"check-{dt.date.today():%Y%m%d}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"checked_at": utcnow_iso(), "host": socket.gethostname(), "links": out}, ensure_ascii=False, indent=1
        ),
        encoding="utf-8",
    )
    bad = {u: v for u, v in out.items() if not v.get("status") or v["status"] >= 400}
    log.info("[provenance] links: %d checked, %d failing", len(out), len(bad))
    return out


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def _records(source: str):
    for f in sorted((PROVENANCE_DIR / source).glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def retrieval_summary(source: str) -> dict:
    """First/last retrieval, files, commits and basis for one source from all its records."""
    first = last = None
    files, commits, kinds, recorded = set(), set(), {}, False

    def see(t):
        nonlocal first, last
        if t:
            first = t if first is None or t < first else first
            last = t if last is None or t > last else last

    for r in _records(source):
        kinds[r.get("kind")] = kinds.get(r.get("kind"), 0) + 1
        if r.get("file"):
            files.add(r["file"])
        if r.get("kind") in ("backfill", "empty", "metadata") and "first_written" in r:
            see(r["first_written"])
            see(r["last_written"])
            continue
        recorded = True
        for q in r.get("requests", []):
            see(q.get("at"))
            see(q.get("last_at"))
        if r.get("kind") in ("download", "empty"):
            see(r.get("written_at"))
        c = (r.get("code") or {}).get("commit")
        if c:
            commits.add(c[:7] + ("+dirty" if (r.get("code") or {}).get("dirty") else ""))
    basis = (
        "recorded"
        if recorded and not kinds.get("backfill")
        else "reconstructed + recorded"
        if recorded
        else "reconstructed"
        if kinds
        else "none"
    )
    return {
        "first": first,
        "last": last,
        "files": len(files),
        "commits": sorted(commits),
        "kinds": kinds,
        "basis": basis,
    }


def _fmt_t(t: str | None) -> str:
    return t[:16].replace("T", " ") if t else "–"


def _link(text: str, url: str | None) -> str:
    return f"[{text}]({url})" if url else text


def _flags(reg: dict) -> list[str]:
    """Licence conditions to watch, as written in PROVENANCE['watch'] (explicit, never guessed from wording)."""
    return list(reg.get("watch") or [])


def _set_licence(record: dict) -> str:
    """As the repository's field says, or ours with its reason where the text of the record is stricter."""
    ours = _published().get(record["dataset"], {})
    if ours.get("remark"):
        return f"{ours['lic']} ({ours['remark']})"
    return record.get("repository_licence") or record.get("licence_registry")


def _published() -> dict:
    from . import published

    return published.DATASETS


def _published_rows() -> list[dict]:
    d = PROVENANCE_DIR / "published" / "records"
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob("*.json"))] if d.is_dir() else []


def report() -> str:
    from soca_fm.registry import credits  # the registry reads this module

    srcs = sources()
    host = socket.gethostname()
    L = [
        "# SOČA-FM data provenance",
        "",
        f"*Generated {utcnow_iso()[:16].replace('T', ' ')} UTC by `python -m soca_fm.ingest provenance --report` "
        f"from `{DATA_DIR}` on {host}. Do not edit by hand: change the `PROVENANCE` dict in the source module "
        "(see D-021) and regenerate.*",
        "",
        "**How to read the retrieval columns.** Times are UTC. *recorded*: from retrieval records written while "
        "downloading (request times, code commit, SHA-256). *reconstructed*: the files were written by code that "
        "predates retrieval records (D-021); first/last are the earliest creation and latest modification time "
        "of the source's files on the download host, and each file has a SHA-256 and MD5 in "
        "`data/provenance/<source>/backfill-<host>.jsonl`. Exact requests for those files follow from the module "
        "code at the time and the logs in `data/logs`.",
        "",
    ]

    problems = registry_problems()
    if problems:
        L += ["> **Registry incomplete:** " + "; ".join(problems), ""]

    L += [
        "## Summary",
        "",
        "| Source | Publisher | Licence | First retrieved | Last retrieved | Files | Basis | Watch |",
        "|---|---|---|---|---|---:|---|---|",
    ]
    summ = {n: retrieval_summary(n) for n in srcs}
    for n, m in srcs.items():
        reg, s = getattr(m, "PROVENANCE", {}) or {}, summ[n]
        pub = reg.get("publisher", "").split(";")[0].split(" (")[0]
        lic = reg.get("licence_short") or reg.get("licence", "").split(";")[0].split(" (")[0]
        L.append(
            f"| [{n}](#{n}) | {pub} | {_link(lic, reg.get('licence_url'))} | {_fmt_t(s['first'])} | "
            f"{_fmt_t(s['last'])} | {s['files']:,} | {s['basis']} | "
            f"{'⚠ [see below](#licence-conditions-to-watch)' if _flags(reg) else ''} |"
        )

    unreg = sorted(p.name for p in RAW_DIR.iterdir() if p.is_dir() and p.name not in srcs) if RAW_DIR.is_dir() else []
    if unreg:
        L += [
            "",
            "> **Data folders without a registered source** (no module with `PROVENANCE` in this code version; "
            "register them): " + ", ".join(f"`raw/{u}/`" for u in unreg),
        ]

    L += [
        "",
        "## Licence conditions to watch",
        "",
        "Before publishing the corpus, a model trained on it, or a commercial use, settle these "
        "(from `PROVENANCE['watch']`):",
        "",
    ]
    for n, m in srcs.items():
        for fl in _flags(getattr(m, "PROVENANCE", {}) or {}):
            L.append(f"- **{n}**: {fl}")

    L += ["", "## Sources", ""]
    for n, m in srcs.items():
        reg, s = getattr(m, "PROVENANCE", {}) or {}, summ[n]
        L += [
            f"### {n}",
            "",
            f"{m.DESCRIPTION}",
            "",
            f"- **Publisher:** {reg.get('publisher', '–')}",
            f"- **Landing page:** {reg.get('landing') or '–'}",
        ]
        if reg.get("unnamed"):
            L.append(f"- **Address not given:** {reg['unnamed']}")
        if reg.get("docs"):
            L.append(f"- **Documentation:** {reg['docs']}")
        L.append("- **Endpoints used by the downloader:** " + ", ".join(f"`{e}`" for e in reg.get("endpoints", [])))
        L.append(f"- **Licence:** {reg.get('licence', '–')} ({reg.get('licence_url') or '–'})")
        L.append(f"- **Attribution:** {credits.filled(reg, None).get('attribution', '–')}")
        for c in reg.get("citations", []):
            L.append(f"- **Cite:** {c}")
        for k, v in (reg.get("products") or {}).items():
            v = v.get("citation", "") + (f" ({v['licence']})" if v.get("licence") else "") if isinstance(v, dict) else v
            L.append(f"- **Product `{k}`:** {v}")
        if reg.get("notes"):
            L.append(f"- **Notes:** {reg['notes']}")
        kinds = ", ".join(f"{k} {v:,}" for k, v in sorted(s["kinds"].items(), key=lambda kv: str(kv[0])))
        L.append(
            f"- **Retrieved:** {_fmt_t(s['first'])} → {_fmt_t(s['last'])} UTC, {s['files']:,} files "
            f"({s['basis']}; records: {kinds or 'none'})"
            + (f"; code {', '.join(s['commits'])}" if s["commits"] else "")
        )
        L.append(f"- **Links and licence checked:** {reg.get('checked', '–')}")
        L.append("")

    rows = _published_rows()
    if rows:
        L += [
            "## Published datasets",
            "",
            "Repository metadata as listed at `listed_at`; the local copy is compared with the repository's MD5 "
            "per file. Records: `data/provenance/published/records/<key>.json`.",
            "",
            "| Key | Citation | Version / published | Licence | Files (local/listed) | MD5 vs repository | "
            "Retrieved | Newer version |",
            "|---|---|---|---|---:|---|---|---|",
        ]
        for r in rows:
            fl = r.get("files", [])
            present = [f for f in fl if f.get("present")]
            ok = sum(1 for f in present if f.get("md5_verified") is True)
            bad = sum(1 for f in present if f.get("md5_verified") is False)
            md5 = (
                "no repository checksum"
                if not any(f.get("md5") for f in fl)
                else f"{ok}/{len(present)} match" + (f", **{bad} differ**" if bad else "")
            )
            got = sorted(f["retrieved_at"] for f in present if f.get("retrieved_at"))
            ver = " / ".join(x for x in (r.get("version"), r.get("publication_date")) if x) or "–"
            newer = (
                f"[{r['newer_version_record']}](https://zenodo.org/records/{r['newer_version_record']})"
                if r.get("newer_version_record")
                else "no"
            )
            L.append(
                f"| {r['dataset']} | {r.get('citation_text', '').replace('|', '/')} | {ver} | "
                f"{_set_licence(r)} | {len(present)}/{len(fl)} | {md5} | "
                f"{_fmt_t(got[0]) if got else '–'} | {newer} |"
            )
        L.append("")

    chk = sorted((PROVENANCE_DIR / "_links").glob("check-*.json"))
    if chk:
        c = json.loads(chk[-1].read_text(encoding="utf-8"))
        bad = {u: v for u, v in c["links"].items() if not v.get("status") or v["status"] >= 400}
        L += [
            "## Link check",
            "",
            f"{len(c['links'])} links in the registries requested {c['checked_at'][:16].replace('T', ' ')} UTC "
            f"from {c['host']}: {len(c['links']) - len(bad)} answered, {len(bad)} failed.",
        ]
        if bad:
            L += ["", "| Link | Result | Used by |", "|---|---|---|"]
            for u, v in bad.items():
                L.append(f"| {u} | {v.get('status') or v.get('error')} | {', '.join(v['sources'])} |")
        L.append("")
    return "\n".join(L) + "\n"
