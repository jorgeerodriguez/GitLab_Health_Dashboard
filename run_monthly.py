#!/usr/bin/env python3
"""Create, collect, import, or export monthly snapshots for GitLab Web Analysis & Reporting.

  python run_monthly.py collect --month 2026-12                        # SME + IAM (default)
  python run_monthly.py collect --month 2026-12 --collectors sme,iam,pulse,sa
  python run_monthly.py collect --month 2026-12 --only iam
  python run_monthly.py collect --month 2026-12 --dry-run

  python run_monthly.py import --month 2026-12 \\
      --sme sme_report.csv --iam-mrs reports/iam/iam_mrs_2026-12-07.csv \\
      --iam-grants reports/iam/iam_grants_2026-12-07.csv \\
      --pulse-dir reports --sa-findings sa_inventory/findings.csv

  python run_monthly.py report --month 2026-12                         # write HTML + Markdown reports
  python run_monthly.py list
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys

from gitlab_web import collect, jobs, metrics, report_html, snapshots
from gitlab_web.paths import REPORTS_DIR


def _resolve_collectors(a) -> list[str]:
    if a.only:
        return [a.only]
    if getattr(a, "collectors", None):
        return [c.strip() for c in a.collectors.split(",") if c.strip()]
    return ["sme", "iam"]


def _write_reports(month: str, out_dir: Path, subgroup: str | None = None) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rep = metrics.build(month, subgroup=subgroup)
    suffix = f"_{subgroup.replace('/', '_')}" if subgroup else ""
    team_p = out_dir / f"gitlab_executive_report_{month}{suffix}_team.html"
    named_p = out_dir / f"gitlab_executive_report_{month}{suffix}_named.html"
    md_p = out_dir / f"gitlab_executive_digest_{month}{suffix}_team.md"
    team_p.write_text(report_html.render(rep, False), encoding="utf-8")
    named_p.write_text(report_html.render(rep, True), encoding="utf-8")
    if hasattr(report_html, "render_markdown_digest"):
        md_p.write_text(report_html.render_markdown_digest(rep, named=False), encoding="utf-8")
        return [team_p, named_p, md_p]
    return [team_p, named_p]


def run_collect(a) -> int:
    snap = snapshots.snapshot_dir(a.month)
    today = date.today().isoformat()
    files: dict[str, Path] = {}
    as_of: dict[str, str] = {}
    failed: list[str] = []
    targets = _resolve_collectors(a)
    n_steps = max(len(targets), 1)

    print(f"Collecting for snapshot {a.month} ({', '.join(targets)})" + (" (dry run)" if a.dry_run else ""), flush=True)
    for idx, domain in enumerate(targets):
        base_prog = idx / n_steps
        if domain == "sme":
            try:
                print("\n[SME]", flush=True)
                jobs.emit_progress_event("Collecting SME", base_prog + 0.05)
                sme_csv = collect.sme(
                    snap, a.sme_group, a.sme_since_days, a.sme_top, not a.sme_no_deep,
                    a.reuse_cache, a.dry_run, workers=a.workers, full_refresh=a.full_refresh,
                )
                files["sme"] = sme_csv
                as_of["sme"] = today
                if (snap / "sme_cache.json").exists():
                    files["sme_cache"] = snap / "sme_cache.json"
                    as_of["sme_cache"] = today
            except Exception as e:
                failed.append(f"SME: {e}")
        elif domain == "iam":
            try:
                print("\n[IAM]", flush=True)
                jobs.emit_progress_event("IAM report", max(base_prog, 0.5 if targets == ["iam"] else 0.85))
                mrs, grants = collect.iam(a.iam_since, a.dry_run, refresh_cache=a.full_refresh)
                if not a.dry_run and not (mrs.exists() and grants.exists()):
                    raise FileNotFoundError(f"expected {mrs.name} and {grants.name}")
                files.update(iam_mrs=mrs, iam_grants=grants)
                as_of.update(iam_mrs=today, iam_grants=today)
            except Exception as e:
                failed.append(f"IAM: {e}")
        elif domain == "pulse":
            try:
                print("\n[PULSE]", flush=True)
                jobs.emit_progress_event("CI/CD Pulse scan", max(base_prog, 0.90))
                p_files = collect.pulse(a.dry_run)
                files.update(p_files)
                for k in p_files:
                    as_of[k] = today
            except Exception as e:
                failed.append(f"PULSE: {e}")
        elif domain == "sa":
            try:
                print("\n[SA]", flush=True)
                jobs.emit_progress_event("Service Accounts scan", max(base_prog, 0.95))
                sa_csv = collect.sa(no_code_scan=a.sa_no_code_scan, dry_run=a.dry_run)
                if not a.dry_run and not sa_csv.exists():
                    raise FileNotFoundError(f"expected {sa_csv}")
                files["sa_findings"] = sa_csv
                as_of["sa_findings"] = today
            except Exception as e:
                failed.append(f"SA: {e}")

    if a.dry_run:
        print("\nDry run: nothing collected or saved.")
        return 0
    if files:
        snapshots.import_files(a.month, files, as_of=as_of, note=f"Collected {today}")
        jobs.emit_progress_event("Done", 1.0)
        print(f"\nSnapshot {a.month} saved: {', '.join(files)}", flush=True)
        if getattr(a, "export_reports", False):
            written = _write_reports(a.month, REPORTS_DIR / "executive")
            print("Exported reports:", ", ".join(str(p) for p in written), flush=True)
    for f in failed:
        print(f"FAILED  {f}", file=sys.stderr, flush=True)
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    imp = sub.add_parser("import", help="copy existing exports into data/<month>/")
    imp.add_argument("--month", required=True, help="YYYY-MM")
    imp.add_argument("--sme", type=Path, help="sme_report.csv")
    imp.add_argument("--sme-cache", type=Path, help="sme_cache.json")
    imp.add_argument("--iam-mrs", type=Path, help="iam_mrs_<date>.csv")
    imp.add_argument("--iam-grants", type=Path, help="iam_grants_<date>.csv")
    imp.add_argument("--pulse-dir", type=Path, help="reports/ folder containing pipelines.csv, jobs.csv, etc.")
    imp.add_argument("--sa-findings", type=Path, help="sa_inventory/findings.csv")
    imp.add_argument("--sme-as-of", default="", help="date the SME export was taken, YYYY-MM-DD")
    imp.add_argument("--iam-as-of", default="", help="date the IAM export was taken, YYYY-MM-DD")
    imp.add_argument("--pulse-as-of", default="", help="date the Pulse export was taken, YYYY-MM-DD")
    imp.add_argument("--sa-as-of", default="", help="date the SA scan was taken, YYYY-MM-DD")
    imp.add_argument("--note", default="")

    col = sub.add_parser("collect", help="run domain collectors, then save the snapshot")
    col.add_argument("--month", default=date.today().strftime("%Y-%m"), help="YYYY-MM (default: this month)")
    col.add_argument("--only", choices=["sme", "iam", "pulse", "sa"], help="run just one collector")
    col.add_argument("--collectors", help="comma-separated subset of sme,iam,pulse,sa (default: sme,iam)")
    col.add_argument("--sme-group", default=collect.SME_GROUP)
    col.add_argument("--sme-since-days", type=int, default=collect.SME_SINCE_DAYS)
    col.add_argument("--sme-top", type=int, default=collect.SME_TOP,
                     help="contributors listed per project in CSV; keep 5 so legacy CSVs stay comparable")
    col.add_argument("--sme-no-deep", action="store_true",
                     help="skip per-file topic collection (faster, but topic views stop matching earlier months)")
    col.add_argument("--workers", type=int, default=collect.SME_WORKERS, help="concurrent GitLab API workers")
    col.add_argument("--full-refresh", action="store_true", help="bypass incremental SME seed cache and IAM diff cache")
    col.add_argument("--reuse-cache", action="store_true",
                     help="rebuild the SME CSV from this month's existing cache (no GitLab calls)")
    col.add_argument("--iam-since", help="YYYY-MM-DD, default: rolling 365 days")
    col.add_argument("--sa-no-code-scan", action="store_true", help="skip repo archive scan during SA inventory")
    col.add_argument("--export-reports", action="store_true", help="also generate HTML + Markdown reports into reports/executive/")
    col.add_argument("--dry-run", action="store_true", help="print the commands and stop")

    rep_p = sub.add_parser("report", help="render HTML (Team + Named) and Markdown digest reports for a snapshot")
    rep_p.add_argument("--month", default=date.today().strftime("%Y-%m"), help="YYYY-MM")
    rep_p.add_argument("--subgroup", default="", help="optional subgroup filter (e.g. devops/terraform)")
    rep_p.add_argument("--out-dir", type=Path, default=REPORTS_DIR / "executive")

    sub.add_parser("list", help="show snapshots and what each contains")
    a = ap.parse_args()

    if a.cmd == "list":
        for m in snapshots.list_snapshots():
            ds = snapshots.manifest(m)["datasets"]
            print(m, ", ".join(f"{k} (as of {v.get('as_of') or '?'})" for k, v in ds.items()) or "(empty)")
        return 0

    if a.cmd == "report":
        written = _write_reports(a.month, a.out_dir, subgroup=a.subgroup or None)
        for p in written:
            print(f"Wrote {p}")
        return 0

    if a.cmd == "collect":
        return run_collect(a)

    files: dict[str, Path] = {}
    for k, v in {
        "sme": a.sme,
        "sme_cache": a.sme_cache,
        "iam_mrs": a.iam_mrs,
        "iam_grants": a.iam_grants,
        "sa_findings": a.sa_findings,
    }.items():
        if v:
            files[k] = v
    if a.pulse_dir:
        pulse_map = {
            "pulse_pipelines": a.pulse_dir / "pipelines.csv",
            "pulse_jobs": a.pulse_dir / "jobs.csv",
            "pulse_runners": a.pulse_dir / "runners.csv",
            "pulse_mrs": a.pulse_dir / "merge_requests.csv",
            "pulse_branches": a.pulse_dir / "branches.csv",
            "pulse_drift": a.pulse_dir / "protection_drift.csv",
        }
        for k, p in pulse_map.items():
            if p.exists():
                files[k] = p

    if not files:
        ap.error("give at least one dataset flag (--sme, --iam-mrs, --pulse-dir, --sa-findings, etc.)")
    missing = [str(p) for p in files.values() if not p.exists()]
    if missing:
        print("file not found:", *missing, sep="\n  ")
        return 1
    as_of = {
        "sme": a.sme_as_of,
        "sme_cache": a.sme_as_of,
        "iam_mrs": a.iam_as_of,
        "iam_grants": a.iam_as_of,
        "sa_findings": a.sa_as_of,
        **{k: a.pulse_as_of for k in files if k.startswith("pulse_")},
    }
    snapshots.import_files(a.month, files, as_of=as_of, note=a.note)
    print(f"snapshot {a.month}: imported {', '.join(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
