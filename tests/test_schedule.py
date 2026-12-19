"""Last / next run of live services from their logs (dashboard/schedule.py)."""
import datetime as dt

from soca_fm.dashboard import schedule


def ts(s):
    return dt.datetime.fromisoformat(s).timestamp()


def line(t, msg, level="INFO   "):
    return f"{t} {level} soca_fm.ingest: {msg}"


def test_loop_waiting_then_running():
    lines = [line("05:16:20", "[eles] saved a.parquet"), line("05:16:26", "eles: next run in 360 min"),
             line("11:16:20", "eles failed: x", "ERROR  "), line("11:16:26", "eles: next run in 360 min")]
    s = schedule.from_log(lines, ts("2026-12-19T11:16:26"), "eles", 360, now=ts("2026-12-19T15:00:00"))
    assert s["last"] == ts("2026-12-19T11:16:26") and s["next"] == ts("2026-12-19T17:16:26")
    assert s["errors"] and s["running_since"] is None
    s = schedule.from_log(lines + [line("17:17:00", "[eles] saved a.parquet")], ts("2026-12-19T17:17:00"), "eles", 360,
                          now=ts("2026-12-19T17:17:30"))
    assert s["next"] is None and s["running_since"] == ts("2026-12-19T17:16:26")


def test_gap_longer_than_a_day_and_restart():
    lines = [line("14:24:18", "x: next run in 10080 min"), line("14:24:30", "[x] saved a.parquet")]
    s = schedule.from_log(lines, ts("2026-12-26T14:24:30"), "x", 10080, now=ts("2026-12-26T14:25:00"))
    assert s["last"] == ts("2026-12-19T14:24:18") and s["running_since"] == ts("2026-12-26T14:24:18")
    s = schedule.from_log(lines[:1], ts("2026-12-19T14:24:18"), "x", 10080, started=ts("2026-12-20T08:00:00"),
                          now=ts("2026-12-20T08:01:00"))
    assert s["running_since"] == ts("2026-12-20T08:00:00") and s["next"] is None


def test_poller_feeds_and_task():
    s = schedule.from_log([line("23:58:00", "[nap] poll 1"), line("00:13:00", "[nap] poll 2")],
                          ts("2026-12-19T00:13:00"), "nap", 15, now=ts("2026-12-19T00:20:00"))
    assert s["next"] == ts("2026-12-19T00:28:00")
    s = schedule.from_feeds([line("14:00:40", "[arso_live] aq: 5 values"), line("14:33:00", "[arso_live] meteo: 6 values")],
                            ts("2026-12-19T14:33:00"), {"aq": 60, "meteo": 30})
    assert s["last"] == ts("2026-12-19T14:33:00") and s["next"] == ts("2026-12-19T15:00:40")
    t = schedule._task({"name": "SOCA-FM a", "state": "Ready", "days": 1, "last": 1, "next": 2, "result": 1,
                        "args": r"/c cd /d D:\x && python.exe -X utf8 -m soca_fm.ingest arso_potresi >> data\logs\a.log 2>&1"})
    assert t["command"] == "arso_potresi" and t["schedule"]["errors"] and t["schedule"]["every_min"] == 1440
