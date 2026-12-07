import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gitlab_web import jobs  # noqa: E402

FAKE = """
import sys, time
print("[SME]", flush=True)
for i in range(8):
    print("→ audacy-inc/devops/p%d" % i, flush=True); time.sleep(0.15)
print("Collected 5 signals from 8 projects → x", flush=True)
print("Wrote x/sme_report.csv", flush=True)
print("[IAM]", flush=True); time.sleep(0.3)
print("Snapshot 2030-01 saved: sme, iam_mrs", flush=True)
"""


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(jobs, "JOB_FILE", tmp_path / ".job.json")
    monkeypatch.setattr(jobs, "LOG_FILE", tmp_path / ".log")
    monkeypatch.setattr(jobs, "_known_project_total", lambda: 8)


def _wait(pred, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        st = jobs.status()
        if pred(st):
            return st
        time.sleep(0.1)
    raise AssertionError(f"timed out; last status: {jobs.status()}")


def test_progress_then_done():
    jobs.start("2030-01", cmd=[sys.executable, "-u", "-c", FAKE, "fakejob"], marker="fakejob")
    assert jobs.is_running()
    mid = _wait(lambda s: s["projects_done"] >= 3)
    assert mid["state"] == "running" and mid["phase"] == "Collecting SME" and 0 < mid["progress"] < 0.9
    end = _wait(lambda s: s["state"] != "running")
    assert end["state"] == "done" and end["progress"] == 1.0 and end["projects_done"] == 8
    _wait(lambda s: not jobs.is_running(), timeout=5)   # the log says "saved" a moment before the process exits


def test_cannot_start_twice():
    jobs.start("2030-01", cmd=[sys.executable, "-c", "import time; time.sleep(30)", "fakejob"], marker="fakejob")
    with pytest.raises(RuntimeError):
        jobs.start("2030-01", cmd=[sys.executable, "-c", "pass", "fakejob"], marker="fakejob")
    jobs.cancel()


def test_cancel_and_failure_states():
    jobs.start("2030-01", cmd=[sys.executable, "-c", "import time; time.sleep(30)", "fakejob"], marker="fakejob")
    assert jobs.cancel()
    assert _wait(lambda s: s["state"] != "running")["state"] == "cancelled"
    jobs.start("2030-01", cmd=[sys.executable, "-c", "print('FAILED  SME: boom')", "fakejob"], marker="fakejob")
    assert _wait(lambda s: s["state"] != "running")["state"] == "failed"


def test_invalid_month_rejected():
    with pytest.raises(ValueError):
        jobs.start("12-2030")


def test_default_command_is_deep_and_can_opt_out():
    assert "--sme-no-deep" not in jobs.command("2030-01")
    assert "--sme-no-deep" in jobs.command("2030-01", deep=False)
    assert jobs.command("2030-01", only="iam")[-2:] == ["--only", "iam"]
