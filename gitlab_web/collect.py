"""Run the domain collectors (SME, GCP IAM, CI/CD Pulse, Service Accounts) and return their output files."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys

from . import snapshots
from .paths import REPORTS_DIR, ROOT, SA_DIR

SME_GROUP = "audacy-inc/devops"
SME_SINCE_DAYS = 365
SME_DEEP = True      # read file paths per commit/MR: needed for topic leaders; earlier months were collected this way
SME_TOP = 5          # keep at 5 for CSV legacy baseline; full app reads untruncated sme_cache.json
SME_WORKERS = 8


def run(cmd: list[str], dry_run: bool) -> None:
    print("  $", " ".join(cmd), flush=True)
    if not dry_run:
        subprocess.run(cmd, cwd=str(ROOT), check=True)


def _find_seed_cache(target_month: str) -> Path | None:
    """Locate the most recent prior snapshot's sme_cache.json for fast incremental delta sync."""
    for m in reversed(snapshots.list_snapshots()):
        if m < target_month:
            candidate = snapshots.snapshot_dir(m) / "sme_cache.json"
            if candidate.exists():
                return candidate
    return None


def sme(
    snapshot_dir: Path,
    group: str = SME_GROUP,
    since_days: int = SME_SINCE_DAYS,
    top: int = SME_TOP,
    deep: bool = SME_DEEP,
    reuse_cache: bool = False,
    dry_run: bool = False,
    workers: int = SME_WORKERS,
    full_refresh: bool = False,
) -> Path:
    """Collect (unless reusing the month's cache) and build sme_report.csv inside the snapshot folder."""
    if not dry_run:
        snapshot_dir.mkdir(parents=True, exist_ok=True)
    cache, out = snapshot_dir / "sme_cache.json", snapshot_dir / "sme_report.csv"
    script = str(ROOT / "Gitlab_SME_List.py")
    if not reuse_cache:
        cmd = [
            sys.executable, script, "collect",
            "--group", group,
            "--since-days", str(since_days),
            "--workers", str(workers),
            "--cache", str(cache),
        ]
        if deep:
            cmd.append("--deep")
        if not full_refresh:
            seed = cache if cache.exists() else _find_seed_cache(snapshot_dir.name)
            if seed is not None and seed.exists():
                cmd += ["--seed-cache", str(seed)]
        run(cmd, dry_run)
    elif not cache.exists() and not dry_run:
        raise FileNotFoundError(f"--reuse-cache given but {cache} does not exist")

    report_args = ["report", "--cache", str(cache), "--format", "csv", "--top", str(top), "--out", str(out)]
    run([
        sys.executable, "-c",
        "import sys; sys.path.insert(0, sys.argv[1]); import Gitlab_SME_List as m; m.main(sys.argv[2:])",
        str(ROOT), *report_args,
    ], dry_run)
    return out


def iam(since: str | None = None, dry_run: bool = False, refresh_cache: bool = False) -> tuple[Path, Path]:
    """Run GitLab_IAM_Report.py with explicit output paths (preventing midnight rollover races)."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    d = REPORTS_DIR / "iam"
    mrs_out = d / f"iam_mrs_{stamp}.csv"
    grants_out = d / f"iam_grants_{stamp}.csv"
    cmd = [
        sys.executable, str(ROOT / "GitLab_IAM_Report.py"),
        "--out-mrs", str(mrs_out),
        "--out-grants", str(grants_out),
    ]
    if since:
        cmd += ["--since", since]
    if refresh_cache:
        cmd.append("--refresh-cache")
    run(cmd, dry_run)
    return mrs_out, grants_out


def pulse(dry_run: bool = False) -> dict[str, Path]:
    """Run GitLab_Pulse.py and return the CSVs produced in reports/."""
    run([sys.executable, str(ROOT / "GitLab_Pulse.py")], dry_run)
    mapping = {
        "pulse_pipelines": REPORTS_DIR / "pipelines.csv",
        "pulse_jobs": REPORTS_DIR / "jobs.csv",
        "pulse_runners": REPORTS_DIR / "runners.csv",
        "pulse_mrs": REPORTS_DIR / "merge_requests.csv",
        "pulse_branches": REPORTS_DIR / "branches.csv",
        "pulse_drift": REPORTS_DIR / "protection_drift.csv",
    }
    return {k: p for k, p in mapping.items() if dry_run or p.exists()}


def sa(group: str | None = None, no_code_scan: bool = False, dry_run: bool = False) -> Path:
    """Run GitLab_Service_Accounts.py and return sa_inventory/findings.csv."""
    cmd = [sys.executable, str(ROOT / "GitLab_Service_Accounts.py"), "--out", str(SA_DIR)]
    if group:
        cmd += ["--group", group]
    if no_code_scan:
        cmd.append("--no-code-scan")
    run(cmd, dry_run)
    return SA_DIR / "findings.csv"
