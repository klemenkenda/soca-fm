"""How fast the API answers, against the budgets of plans 08 and 11 (their acceptance checks).

    python scripts/api_latency.py http://127.0.0.1:8001            # finds a quantity, an entity and series itself
    python scripts/api_latency.py http://127.0.0.1:8001 --quantity air_temperature --series 412 --long-series 9
    python scripts/api_latency.py http://127.0.0.1:8001 --token <api token> --runs 20
    python scripts/api_latency.py http://127.0.0.1:8001 --only "open alerts"     # one question, within the anonymous limit

Each question is asked cold (an argument the cache has not seen, so the database answers) and warm
(the same request again), ``--runs`` times each; the table shows the median and the slowest in
milliseconds and whether the median is within the budget. Run it on the machine that serves, from
localhost, and once more while a NAP poll is being loaded: the numbers must not differ.

The exit code is 1 when a budget is missed. Standard library only. An anonymous caller may ask 60
times a minute: for more runs than that allows give a token, or set SOCA_FM_API_RATE_ANONYMOUS on
the server for the measurement.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

V1 = "/api/v1"
BUDGET_MS = {"latest, whole country": 100, "one entity": 100, "series data, 7 days": 100, "series data, 30 years": 500, "open alerts": 50}


class Api:
    def __init__(self, base: str, token: str | None):
        self.base, self.headers = base.rstrip("/") + V1, {"Accept-Encoding": "gzip"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"

    def get(self, path: str, **params) -> tuple[float, bytes, dict]:
        """Seconds until the whole answer is read, the answer as sent, and its headers."""
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        request = urllib.request.Request(self.base + path + ("?" + query if query else ""), headers=self.headers)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=60) as r:
                body, headers = r.read(), r.headers       # headers: names in any case
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{e.code} for {request.full_url}: {e.read()[:300].decode('utf-8', 'replace')}") from None
        return time.perf_counter() - t0, body, headers

    def json(self, path: str, **params):
        import gzip

        _, body, headers = self.get(path, **params)
        return json.loads(gzip.decompress(body) if headers.get("Content-Encoding") == "gzip" else body)


def measure(api: Api, path: str, params: dict, runs: int) -> dict:
    cold, warm, size = [], [], 0
    for i in range(runs):
        stamp = f"{time.time_ns()}-{i}"                           # an argument nobody has asked with before
        took, _, headers = api.get(path, **params, _=stamp)
        if headers.get("X-Cache") != "miss":
            raise SystemExit(f"{path}: expected a miss, got {headers.get('X-Cache')}")
        cold.append(took * 1000)
        for _ in range(20):                                       # each worker has its own cache: ask until one has it
            took, body, headers = api.get(path, **params, _=stamp)
            if headers.get("X-Cache") == "hit":
                break
        else:
            raise SystemExit(f"{path}: never answered from the cache")
        warm.append(took * 1000)
        size = len(body)
    return {"cold": cold, "warm": warm, "bytes": size}


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("base", help="where the API is, e.g. http://127.0.0.1:8001")
    parser.add_argument("--token", help="an API token; without one the caller is anonymous")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only", action="append", choices=sorted(BUDGET_MS), help="ask only this question (repeatable)")
    parser.add_argument("--quantity", help="for latest; default: the quantity measured at most entities")
    parser.add_argument("--series", type=int, help="for seven days of data; default: one of that quantity")
    parser.add_argument("--long-series", type=int, help="for thirty years of data; default: the longest of the first 1000")
    args = parser.parse_args()
    api = Api(args.base, args.token)

    ready = api.json("/ready")
    print(f"schema {ready['schema_revision']}, loader lag {ready['loader_lag_s']} s")
    quantity = args.quantity
    if not quantity:
        counts = {q["code"]: len(api.json("/latest", quantity=q["code"])["items"]) for q in api.json("/quantities")["items"][:12]}
        quantity = max(counts, key=counts.get)
    items = api.json("/latest", quantity=quantity)["items"]
    if not items:
        raise SystemExit(f"nothing measures {quantity}: is the database filled?")
    series_id = args.series
    if not series_id:                                             # a series of the quantity that has values, the freshest
        some = [s for s in api.json("/series", quantity=quantity, limit=1000)["items"] if s["last_ts"]]
        if not some:
            raise SystemExit(f"no series of {quantity} has values among the first 1000: name one with --series")
        series_id = max(some, key=lambda s: s["last_ts"])["series_id"]
    series = api.json(f"/series/{series_id}")
    long_id = args.long_series
    if not long_id:
        some = [s for s in api.json("/series", limit=1000)["items"] if s["first_ts"] and s["last_ts"]]
        long_id = max(some, key=lambda s: (s["last_ts"][:10] > s["first_ts"][:10], int(s["last_ts"][:4]) - int(s["first_ts"][:4])))["series_id"]
    long = api.json(f"/series/{long_id}")
    end = dt.datetime.fromisoformat(series["last_ts"].replace("Z", "+00:00")) + dt.timedelta(seconds=1)
    long_end = dt.datetime.fromisoformat(long["last_ts"].replace("Z", "+00:00")) + dt.timedelta(seconds=1)
    print(f"quantity {quantity}: {len(items)} entities; series {series_id} ({series['key']}); "
          f"long series {long_id} ({long['first_ts'][:10]} to {long['last_ts'][:10]}, {long['n_obs']} values)")

    cases = [
        ("latest, whole country", "/latest", {"quantity": quantity}),
        ("one entity", f"/entities/{series['entity_id'] or items[0]['entity_id']}", {}),
        ("series data, 7 days", f"/series/{series_id}/data", {"start": iso(end - dt.timedelta(days=7)), "end": iso(end)}),
        ("series data, 30 years", f"/series/{long_id}/data",
         {"start": iso(long_end - dt.timedelta(days=365.25 * 30)), "end": iso(long_end)}),
        ("open alerts", "/alerts", {"state": "open"}),            # plan 11: the banner of every page asks this
    ]
    print(f"\n{'question':24} {'budget':>7} {'cold med':>9} {'cold max':>9} {'warm med':>9} {'warm max':>9} {'bytes':>9}  ok")
    missed = 0
    for name, path, params in cases:
        if args.only and name not in args.only:
            continue
        m = measure(api, path, params, args.runs)
        cold, warm = statistics.median(m["cold"]), statistics.median(m["warm"])
        ok = max(cold, warm) <= BUDGET_MS[name]
        missed += not ok
        print(f"{name:24} {BUDGET_MS[name]:>7} {cold:>9.1f} {max(m['cold']):>9.1f} {warm:>9.1f} {max(m['warm']):>9.1f} "
              f"{m['bytes']:>9}  {'yes' if ok else 'NO'}")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
