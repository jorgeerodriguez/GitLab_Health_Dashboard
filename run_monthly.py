#!/usr/bin/env python3
"""Create or fill a monthly snapshot for the GitLab Web Analysis & Reporting app.

  python run_monthly.py import --month 2026-12 \\
      --sme sme_report.csv --iam-mrs reports/iam/iam_mrs_2026-12-07.csv \\
      --iam-grants reports/iam/iam_grants_2026-12-07.csv
  python run_monthly.py list

  python run_monthly.py collect --month 2026-12            # run both collectors, then snapshot
  python run_monthly.py collect --month 2026-12 --only iam
  python run_monthly.py collect --month 2026-12 --dry-run  # show the commands, call nothing

`import` copies exports that already exist; `collect` runs the collectors first (read-only
GitLab API calls using the token in .env). SME is slow: it reads ~200 projects.
"""

import argparse
import sys
from pathlib import Path

from datetime import date

from gitlab_web import collect, snapshots
from gitlab_web.paths import ROOT


def run_collect(a) -> int:
    snap = snapshots.snapshot_dir(a.month)
    today = date.today().isoformat()
    files: dict[str, Path] = {}
    as_of: dict[str, str] = {}
    failed = []
    print(f"Collecting for snapshot {a.month}" + (" (dry run)" if a.dry_run else ""), flush=True)
    if a.only in (None, "sme"):
        try:
            print("\n[SME]", flush=True)
            files["sme"] = collect.sme(snap, a.sme_group, a.sme_since_days, a.sme_top, not a.sme_no_deep, a.reuse_cache, a.dry_run)
            as_of["sme"] = today
        except Exception as e:  # keep going: IAM can still succeed
            failed.append(f"SME: {e}")
    if a.only in (None, "iam"):
        try:
            print("\n[IAM]", flush=True)
            mrs, grants = collect.iam(a.iam_since, a.dry_run)
            if not a.dry_run and not (mrs.exists() and grants.exists()):
                raise FileNotFoundError(f"expected {mrs.name} and {grants.name} in reports/iam/")
            files.update(iam_mrs=mrs, iam_grants=grants)
            as_of.update(iam_mrs=today, iam_grants=today)
        except Exception as e:
            failed.append(f"IAM: {e}")
    if a.dry_run:
        print("\nDry run: nothing collected or saved.")
        return 0
    if files:
        snapshots.import_files(a.month, files, as_of=as_of, note=f"Collected {today}")
        print(f"\nSnapshot {a.month} saved: {', '.join(files)}")
    for f in failed:
        print(f"FAILED  {f}", file=sys.stderr)
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import", help="copy existing exports into data/<month>/")
    imp.add_argument("--month", required=True, help="YYYY-MM")
    imp.add_argument("--sme", type=Path, help="sme_report.csv")
    imp.add_argument("--iam-mrs", type=Path, help="iam_mrs_<date>.csv")
    imp.add_argument("--iam-grants", type=Path, help="iam_grants_<date>.csv")
    imp.add_argument("--sme-as-of", default="", help="date the SME export was taken, YYYY-MM-DD")
    imp.add_argument("--iam-as-of", default="", help="date the IAM export was taken, YYYY-MM-DD")
    imp.add_argument("--note", default="")
    col = sub.add_parser("collect", help="run the SME and/or IAM collectors, then save the snapshot")
    col.add_argument("--month", default=date.today().strftime("%Y-%m"), help="YYYY-MM (default: this month)")
    col.add_argument("--only", choices=["sme", "iam"], help="run just one collector")
    col.add_argument("--sme-group", default=collect.SME_GROUP)
    col.add_argument("--sme-since-days", type=int, default=collect.SME_SINCE_DAYS)
    col.add_argument("--sme-top", type=int, default=collect.SME_TOP,
                     help="contributors listed per project; keep 5 so months stay comparable")
    col.add_argument("--sme-no-deep", action="store_true",
                     help="skip per-file topic collection (faster, but topic views stop matching earlier months)")
    col.add_argument("--reuse-cache", action="store_true",
                     help="rebuild the SME CSV from this month's existing cache (no GitLab calls)")
    col.add_argument("--iam-since", help="YYYY-MM-DD, default: start of this year")
    col.add_argument("--dry-run", action="store_true", help="print the commands and stop")
    sub.add_parser("list", help="show snapshots and what each contains")
    a = ap.parse_args()

    if a.cmd == "list":
        for m in snapshots.list_snapshots():
            ds = snapshots.manifest(m)["datasets"]
            print(m, ", ".join(f"{k} (as of {v.get('as_of') or '?'})" for k, v in ds.items()) or "(empty)")
        return 0

    if a.cmd == "collect":
        return run_collect(a)

    files = {k: v for k, v in {"sme": a.sme, "iam_mrs": a.iam_mrs, "iam_grants": a.iam_grants}.items() if v}
    if not files:
        ap.error("give at least one of --sme, --iam-mrs, --iam-grants")
    missing = [str(p) for p in files.values() if not p.exists()]
    if missing:
        print("file not found:", *missing, sep="\n  ")
        return 1
    as_of = {"sme": a.sme_as_of, "iam_mrs": a.iam_as_of, "iam_grants": a.iam_as_of}
    snapshots.import_files(a.month, files, as_of=as_of, note=a.note)
    print(f"snapshot {a.month}: imported {', '.join(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
