"""The machine record (jobs/machine.py), the other machine's copy (jobs/peer_status.py) and how
report.machines puts them together for the operators' page."""

import json
import os
import subprocess
import sys
import time

import pytest

from soca_fm.jobs import common as C
from soca_fm.jobs import machine as M
from soca_fm.jobs import peer_status as P
from soca_fm.jobs import report


@pytest.fixture
def jobs_dir(tmp_path, monkeypatch):
    for name, sub in (("JOBS", "jobs"), ("RUNS", "jobs/runs"), ("LOGS", "logs")):
        monkeypatch.setattr(C, name, tmp_path / sub)
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(C, "STATE", tmp_path / "jobs" / "state.json")
    monkeypatch.setattr(C, "HISTORY", tmp_path / "jobs" / "history.jsonl")
    monkeypatch.setattr(C, "DATA_DIR", tmp_path)
    return tmp_path


def _sleeper(*marks: str) -> subprocess.Popen:
    """A Python process that waits; ``marks`` end up in its command line."""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", *marks])


def test_the_record_holds_the_machine_its_jobs_and_what_runs_beside_them(jobs_dir):
    job, by_hand = _sleeper(), _sleeper("soca_fm.store.loader", "backfill", "--source", "x", "token=abc")
    managed = _sleeper("soca_fm.jobs.child", "--job", "nap")
    try:
        time.sleep(0.5)
        m = M.Machine()
        out = m.update(1000.0, {"nap": {"pid": job.pid}, "gone": {"pid": None}})
        assert out is not None and m.update(1010.0, {}) is None  # at most every SAMPLE_S
        on_disk = json.loads((jobs_dir / "jobs" / M.FILE).read_text(encoding="utf-8"))
        assert on_disk["facts"]["host"] and on_disk["facts"]["cores"] >= 1 and on_disk["facts"]["memory_bytes"] > 0
        sample = on_disk["sample"]
        assert [d["data"] for d in sample["disks"]].count(True) == 1 and sample["disks"][0]["data"]
        assert 0 <= sample["memory_pct"] <= 100 and sample["cpu_pct"] is not None
        jobs = {p["job"]: p for p in sample["processes"]}
        assert set(jobs) == {"supervisor", "nap"} and jobs["nap"]["pid"] == job.pid and jobs["nap"]["rss"] > 0
        others = {p["pid"]: p for p in sample["others"]}
        assert by_hand.pid in others and managed.pid not in others and job.pid not in others
        assert "abc" not in others[by_hand.pid]["command"]  # cleaned like a log line
        assert 0 < len(sample["top"]) <= M.TOP_N and all(p["rss"] >= 0 for p in sample["top"])
        assert len(on_disk["history"]) == 1 and on_disk["history"][0][0] == 1000
        m.update(1000.0 + M.SAMPLE_S, {})  # a sample, not yet a new point of the history
        m.update(1000.0 + M.HISTORY_S, {})
        assert len(M.Machine().history) == 2  # the history survives a restart of the supervisor
    finally:
        for p in (job, by_hand, managed):
            p.kill()
            p.wait()


def test_without_psutil_the_disks_are_still_there(jobs_dir, monkeypatch):
    monkeypatch.setattr(M, "psutil", None)
    out = M.Machine().update(1.0, {"nap": {"pid": os.getpid()}})
    assert out["sample"]["disks"][0]["data"] and out["sample"]["processes"] == [] and out["sample"]["cpu_pct"] is None
    assert out["facts"]["memory_bytes"] is None and out["history"][0][1] is None


def test_the_other_machine_is_kept_with_why_it_did_not_answer(jobs_dir, monkeypatch):
    from soca_fm.ingest import _arso_net
    from soca_fm.jobs import pull_backup

    monkeypatch.setattr(_arso_net, "HOST", "someone@backup.example")
    answer = {"machine": {"facts": {"host": "atena"}}, "snapshot": {"host": "atena", "age_s": 5}, "exported": 1.0}
    monkeypatch.setattr(pull_backup, "ssh", lambda cmd, timeout=600: json.dumps(answer).encode())
    assert P.main() == 0
    first = C.read_json(jobs_dir / "jobs" / P.FILE)
    assert first["data"] == answer and first["error"] is None and first["answered"]

    def down(cmd, timeout=600):
        raise RuntimeError("ssh exit 255: connect to host backup.example port 22: timed out, see https://x?token=s")

    monkeypatch.setattr(pull_backup, "ssh", down)
    assert P.main() == 1
    second = C.read_json(jobs_dir / "jobs" / P.FILE)
    assert second["data"] == answer and second["answered"] == first["answered"]  # the last answer stays
    assert "timed out" in second["error"] and "token=s" not in second["error"]
    monkeypatch.setattr(_arso_net, "HOST", "")
    assert P.main() == 1 and "not set" in C.read_json(jobs_dir / "jobs" / P.FILE)["error"]


def test_the_page_gets_this_machine_and_the_other(jobs_dir):
    now = time.time()
    C.write_json(
        C.STATE,
        {
            "at": now - 5,
            "host": "sentinel",
            "role": "sentinel",
            "started": now - 60,
            "clock_offset_s": 0.4,
            "services": {"nap": {"kind": "loop"}},
            "jobs": {"nap": {"state": "running"}},
            "alerts": {"open": {}},
        },
    )
    C.write_json(
        C.JOBS / M.FILE, {"facts": {"host": "sentinel"}, "sample": {"at": now}, "history": [[now, 1, 2, 3, None]]}
    )
    assert [m["name"] for m in report.machines()] == ["sentinel"]  # no copy of the other machine yet
    theirs = {
        "host": "atena",
        "role": "atena",
        "age_s": 10,
        "jobs": {"nap": {"state": "running"}},
        "alerts": {"open": []},
    }
    C.write_json(
        C.JOBS / P.FILE,
        {
            "name": "atena",
            "answered": now - 100,
            "error": None,
            "data": {"machine": None, "snapshot": theirs, "exported": now - 100},
        },
    )
    here, there = report.machines()
    assert here["here"] and here["clock_offset_s"] == 0.4 and here["history"] and 4 < here["age_s"] < 60
    assert not there["here"] and there["name"] == "atena" and there["facts"] is None and there["history"] == []
    assert 105 < there["age_s"] < 160  # its record was 10 s old when it answered, 100 s ago


def test_the_graphics_cards_as_nvidia_smi_tells_them():
    text = "34, 7, 2023, 11264, 37.81, 260.00, NVIDIA GeForce RTX 2080 Ti\n[N/A], 0, 1, 2, [N/A], [N/A], Odd, Card\n\n"
    first, second = M.parse_gpus(text)
    assert first["name"] == "NVIDIA GeForce RTX 2080 Ti" and first["temp_c"] == 34 and first["gpu_pct"] == 7
    assert first["memory_total"] == 11 * 2**30 and first["power_w"] == 37.81
    assert second["name"] == "Odd, Card" and second["temp_c"] is None and second["power_limit_w"] is None


def test_a_graphics_card_that_does_not_answer_is_left_alone_for_a_while(jobs_dir, monkeypatch):
    asked = []
    monkeypatch.setattr(M, "gpus", lambda: asked.append(1))  # None: failed or hung
    m = M.Machine()
    for now in (1000.0, 1000.0 + M.SAMPLE_S, 1000.0 + M.GPU_RETRY_S):
        assert m.update(now, {})["sample"]["gpus"] == []
    assert len(asked) == 2
    card = {"name": "x", "gpu_pct": 5.0, "memory_used": 1.0, "memory_total": 4.0, "temp_c": 40.0}
    monkeypatch.setattr(M, "gpus", lambda: [card, {**card, "temp_c": 60.0, "gpu_pct": None}])
    assert m.update(1000.0 + 3 * M.GPU_RETRY_S, {})["history"][-1][5:] == [5.0, 25.0, 60.0]  # the highest of the two


def test_a_driver_that_hangs_does_not_hold_the_record(monkeypatch):
    real = subprocess.Popen
    monkeypatch.setattr(M.shutil, "which", lambda name: "nvidia-smi")
    monkeypatch.setattr(M, "GPU_TIMEOUT_S", 0.5)
    monkeypatch.setattr(
        M.subprocess, "Popen", lambda q, **k: real([sys.executable, "-c", "import time; time.sleep(30)"], **k)
    )
    t = time.time()
    assert M.gpus() is None and time.time() - t < 10
