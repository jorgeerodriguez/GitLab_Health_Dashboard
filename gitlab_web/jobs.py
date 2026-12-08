"""Run `run_monthly.py collect` as a detached background job and report its progress.

The job survives page reloads and Streamlit restarts: it runs in its own process group,
writes structured JSONL events alongside a human-readable log, and tracks PID liveness.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from . import snapshots
from .paths import DATA_DIR, ROOT

JOB_FILE = DATA_DIR / ".collect_job.json"
LOG_FILE = DATA_DIR / ".collect.log"
EVENTS_FILE = DATA_DIR / ".collect_events.jsonl"
_PROCS: dict[int, subprocess.Popen] = {}   # reap children we started so they don't linger as zombies


def emit_progress_event(phase: str, progress: float, detail: str = "") -> None:
    """Emit a structured JSONL event from `run_monthly.py` for clean UI progress tracking."""
    try:
        EVENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {"ts": time.time(), "phase": phase, "progress": round(float(progress), 4), "detail": detail}
        with EVENTS_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload) + "\n")
    except OSError:
        pass


def _alive(pid: int, marker: str) -> bool:
    proc = _PROCS.get(pid)
    if proc is not None:
        if proc.poll() is not None:
            _PROCS.pop(pid, None)
            return False
        return True
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
    return marker in out    # guards against the pid having been reused by something else


def _known_project_total() -> int:
    """Projects in the most recent SME cache, used as the denominator for the progress bar."""
    for m in reversed(snapshots.list_snapshots()):
        cache = snapshots.snapshot_dir(m) / "sme_cache.json"
        if cache.exists():
            try:
                return len(json.loads(cache.read_text())["projects"])
            except (OSError, ValueError, KeyError):
                return 0
    return 0


def is_running() -> bool:
    job = _read_job()
    return bool(job) and _alive(job["pid"], job.get("marker", "run_monthly.py"))


def _read_job() -> dict | None:
    return json.loads(JOB_FILE.read_text()) if JOB_FILE.exists() else None


def command(
    month: str,
    only: str | None = None,
    deep: bool = True,
    collectors: list[str] | None = None,
    full_refresh: bool = False,
) -> list[str]:
    cmd = [sys.executable, "-u", str(ROOT / "run_monthly.py"), "collect", "--month", month]
    if collectors:
        cmd += ["--collectors", ",".join(collectors)]
    if full_refresh:
        cmd.append("--full-refresh")
    if not deep:
        cmd.append("--sme-no-deep")
    if only:
        cmd += ["--only", only]
    return cmd


def start(
    month: str,
    only: str | None = None,
    deep: bool = True,
    cmd: list[str] | None = None,
    marker: str = "run_monthly.py",
    collectors: list[str] | None = None,
    full_refresh: bool = False,
) -> dict:
    if is_running():
        raise RuntimeError("A collection is already running.")
    snapshots.snapshot_dir(month)   # validates the month format
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if EVENTS_FILE.exists():
        EVENTS_FILE.unlink(missing_ok=True)
    cmd = cmd or command(month, only=only, deep=deep, collectors=collectors, full_refresh=full_refresh)
    with LOG_FILE.open("w", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True)
    _PROCS[proc.pid] = proc
    job = {
        "pid": proc.pid,
        "month": month,
        "only": only,
        "collectors": collectors,
        "started_at": time.time(),
        "log": str(LOG_FILE),
        "events": str(EVENTS_FILE),
        "total_projects": _known_project_total(),
        "marker": marker,
        "cancelled": False,
    }
    JOB_FILE.write_text(json.dumps(job))
    return job


def cancel() -> bool:
    job = _read_job()
    if not job or not _alive(job["pid"], job.get("marker", "run_monthly.py")):
        return False
    job["cancelled"] = True
    JOB_FILE.write_text(json.dumps(job))
    os.killpg(os.getpgid(job["pid"]), signal.SIGTERM)
    return True


def _latest_structured_event(job: dict) -> dict | None:
    ev_path = Path(job.get("events") or "")
    if not ev_path.is_file():
        return None
    try:
        lines = ev_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for raw in reversed(lines):
            if raw.strip():
                ev = json.loads(raw)
                if ev.get("ts", 0) >= job.get("started_at", 0) - 1:
                    return ev
    except Exception:
        return None
    return None


def status() -> dict | None:
    """Current or last job: state, phase, progress (0-1), counts, elapsed seconds, rough ETA, log tail."""
    job = _read_job()
    if not job:
        return None
    log = Path(job["log"])
    lines = log.read_text(errors="replace").splitlines() if log.exists() else []
    running = _alive(job["pid"], job.get("marker", "run_monthly.py"))
    done = sum(l.startswith("→") for l in lines)
    errors = sum(l.startswith("  !") for l in lines)
    saved = any(l.startswith("Snapshot") and "saved" in l for l in lines)
    failed = any(l.startswith("FAILED") or l.startswith("Traceback") for l in lines)
    collected = any(l.startswith("Collected ") and "signals" in l for l in lines)
    wrote_sme = any(l.startswith("Wrote ") and "sme_report" in l for l in lines)
    in_iam = "[IAM]" in lines
    in_pulse = "[PULSE]" in lines
    in_sa = "[SA]" in lines
    total, only = job.get("total_projects", 0), job.get("only")
    elapsed = (time.time() - job["started_at"]) if running else (log.stat().st_mtime - job["started_at"] if log.exists() else 0)

    ev = _latest_structured_event(job)

    if saved and not failed:
        state, phase = "done", "Done"
    elif running:
        state = "running"
        if ev and ev.get("phase"):
            phase = str(ev["phase"])
        else:
            phase = (
                "Service Accounts scan" if in_sa
                else "CI/CD Pulse scan" if in_pulse
                else "IAM report" if in_iam
                else "Building SME report" if (collected or wrote_sme)
                else "Collecting SME" if "[SME]" in lines
                else "Starting"
            )
    else:
        state = "cancelled" if job.get("cancelled") else "failed"
        phase = "Cancelled" if job.get("cancelled") else "Failed"

    sme_frac = min(done / total, 1.0) if total else 0.0
    if state == "done":
        progress = 1.0
    elif ev and "progress" in ev and phase != "Collecting SME":
        progress = min(max(float(ev["progress"]), 0.05), 0.99)
    elif only == "iam":
        progress = 0.5
    elif phase == "Service Accounts scan":
        progress = 0.96
    elif phase == "CI/CD Pulse scan":
        progress = 0.94
    elif phase == "IAM report":
        progress = 0.93
    elif phase == "Building SME report":
        progress = 0.92
    else:
        progress = 0.9 * sme_frac

    eta = None
    if state == "running" and "SME" in phase and done >= 5 and total > done:
        eta = elapsed / done * (total - done)
    return {
        "state": state,
        "phase": phase,
        "progress": progress,
        "month": job["month"],
        "only": only,
        "projects_done": done,
        "projects_total": total,
        "errors": errors,
        "elapsed": elapsed,
        "eta": eta,
        "tail": lines[-16:],
    }
