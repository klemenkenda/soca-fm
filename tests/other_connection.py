"""What another connection, as the live loader has one, sees and can do while a repair runs."""

from soca_fm.ingest import common


def writes(store):
    """Writes every value and every line of the ledger again. One that the repair still holds fails the test."""
    with store.connect() as c:
        c.execute("SET LOCAL lock_timeout = '2s'")
        n = c.execute("UPDATE obs SET flag = flag").rowcount
        c.execute("UPDATE ingest_file SET error = error")
    return n


def notices(store, monkeypatch):
    """[(path, whether the ledger knew the file as it is when its notice went out)], filled while tables are written."""
    seen, tell = [], common.write_notice

    def told(source, path, sha256, *rest):
        with store.connect() as c:
            known = c.execute("SELECT 1 FROM ingest_file WHERE path = %s AND sha256 = %s AND status = 'loaded'", [path, sha256])
            seen.append((path, known.fetchone() is not None))
        return tell(source, path, sha256, *rest)

    monkeypatch.setattr(common, "write_notice", told)
    return seen
