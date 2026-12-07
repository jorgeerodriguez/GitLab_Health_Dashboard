"""Run the existing collectors and return the files they produced.

The SME and IAM scripts stay the source of truth for how data is gathered; this
module only runs them with the same parameters each month and finds their output.
"""

import subprocess
import sys
from datetime import date
from pathlib import Path

from .paths import ROOT

SME_GROUP = "audacy-inc/devops"
SME_SINCE_DAYS = 365
SME_DEEP = True      # read file paths per commit/MR: needed for topic leaders; earlier months were collected this way
SME_TOP = 5   # keep at 5 so months stay comparable; a larger value changes every share and rank


def run(cmd: list[str], dry_run: bool) -> None:
    print("  $", " ".join(cmd), flush=True)
    if not dry_run:
        subprocess.run(cmd, cwd=str(ROOT), check=True)


def sme(snapshot_dir: Path, group: str = SME_GROUP, since_days: int = SME_SINCE_DAYS, top: int = SME_TOP,
        deep: bool = SME_DEEP, reuse_cache: bool = False, dry_run: bool = False) -> Path:
    """Collect (unless reusing the month's cache) and build sme_report.csv inside the snapshot folder."""
    if not dry_run:
        snapshot_dir.mkdir(parents=True, exist_ok=True)
    cache, out = snapshot_dir / "sme_cache.json", snapshot_dir / "sme_report.csv"
    script = str(ROOT / "Gitlab_SME_List.py")
    if not reuse_cache:
        run([sys.executable, script, "collect", "--group", group, "--since-days", str(since_days),
             "--cache", str(cache)] + (["--deep"] if deep else []), dry_run)
    elif not cache.exists() and not dry_run:
        raise FileNotFoundError(f"--reuse-cache given but {cache} does not exist")
    # Call main() directly: the script's __main__ block tests the GitLab connection first,
    # which a report built from an existing cache does not need (works offline).
    report_args = ["report", "--cache", str(cache), "--format", "csv", "--top", str(top), "--out", str(out)]
    run([sys.executable, "-c",
         "import sys; sys.path.insert(0, sys.argv[1]); import Gitlab_SME_List as m; m.main(sys.argv[2:])",
         str(ROOT), *report_args], dry_run)
    return out


def iam(since: str | None = None, dry_run: bool = False) -> tuple[Path, Path]:
    """Run GitLab_IAM_Report.py and return the (mrs, grants) CSVs it wrote today."""
    cmd = [sys.executable, str(ROOT / "GitLab_IAM_Report.py")] + (["--since", since] if since else [])
    run(cmd, dry_run)
    today = date.today().isoformat()
    d = ROOT / "reports" / "iam"
    return d / f"iam_mrs_{today}.csv", d / f"iam_grants_{today}.csv"
