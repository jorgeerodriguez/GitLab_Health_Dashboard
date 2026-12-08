"""CI/CD, runner, open-MR, and repo-hygiene analytics (GitLab Pulse domain) for the unified web portal."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from . import snapshots
from .identities import Identities
from .paths import DATA_DIR, PULSE_HISTORY_DIR, REPORTS_DIR


@dataclass
class PulseSummary:
    available: bool
    source_kind: str            # "snapshot" | "reports_latest" | "none"
    as_of: str
    pipelines: pd.DataFrame = field(default_factory=pd.DataFrame)
    jobs: pd.DataFrame = field(default_factory=pd.DataFrame)
    runners: pd.DataFrame = field(default_factory=pd.DataFrame)
    open_mrs: pd.DataFrame = field(default_factory=pd.DataFrame)
    branches: pd.DataFrame = field(default_factory=pd.DataFrame)
    drift: pd.DataFrame = field(default_factory=pd.DataFrame)
    history_trends: pd.DataFrame = field(default_factory=pd.DataFrame)
    stage_pareto: pd.DataFrame = field(default_factory=pd.DataFrame)
    metrics: dict = field(default_factory=dict)


def _read_optional_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except Exception:
        return pd.DataFrame()


def _subgroup_of(project_path: object) -> str:
    s = str(project_path or "").removeprefix("audacy-inc/")
    parts = s.split("/")
    return "/".join(parts[:2]) if len(parts) >= 3 else parts[0]


def _load_history_trends(history_dir: Path = PULSE_HISTORY_DIR) -> pd.DataFrame:
    """Aggregate historical Parquet runs into one clean time-series DataFrame."""
    pip_p = history_dir / "pipelines.parquet"
    if not pip_p.exists():
        return pd.DataFrame()
    try:
        pip = pd.read_parquet(pip_p)
    except Exception:
        return pd.DataFrame()
    if pip.empty or "snapshot_at" not in pip.columns:
        return pd.DataFrame()

    pip["snapshot_dt"] = pd.to_datetime(pip["snapshot_at"], utc=True, errors="coerce")
    trend = (
        pip.groupby("snapshot_dt", as_index=False)
        .agg(
            projects=("project_path", "nunique"),
            mean_success_rate=("success_rate", "mean"),
            healthy_projects=("category", lambda s: int((s == "healthy").sum())),
            unhealthy_projects=("category", lambda s: int((s == "unhealthy").sum())),
            p90_duration_s=("last_duration_seconds", lambda s: float(s.dropna().quantile(0.9)) if s.notna().any() else 0.0),
            p90_queue_s=("last_queued_duration_seconds", lambda s: float(s.dropna().quantile(0.9)) if s.notna().any() else 0.0),
        )
        .sort_values("snapshot_dt")
    )
    trend["healthy_pct"] = (100.0 * trend["healthy_projects"] / trend["projects"].clip(lower=1)).round(1)

    # Enrich with stale MRs, offline runners, and protection violations if present
    mr_p = history_dir / "merge_requests.parquet"
    if mr_p.exists():
        try:
            mr_h = pd.read_parquet(mr_p, columns=["snapshot_at", "is_stale", "is_blocked"])
            mr_h["snapshot_dt"] = pd.to_datetime(mr_h["snapshot_at"], utc=True, errors="coerce")
            mr_agg = mr_h.groupby("snapshot_dt", as_index=False).agg(
                stale_mrs=("is_stale", "sum"),
                blocked_mrs=("is_blocked", "sum"),
            )
            trend = trend.merge(mr_agg, on="snapshot_dt", how="left")
        except Exception:
            pass

    run_p = history_dir / "runners.parquet"
    if run_p.exists():
        try:
            r_h = pd.read_parquet(run_p, columns=["snapshot_at", "status"])
            r_h["snapshot_dt"] = pd.to_datetime(r_h["snapshot_at"], utc=True, errors="coerce")
            r_agg = r_h.groupby("snapshot_dt", as_index=False).agg(
                offline_runners=("status", lambda s: int(s.isin(["offline", "stale"]).sum()))
            )
            trend = trend.merge(r_agg, on="snapshot_dt", how="left")
        except Exception:
            pass

    dr_p = history_dir / "protection_drift.parquet"
    if dr_p.exists():
        try:
            d_h = pd.read_parquet(dr_p, columns=["snapshot_at", "violations"])
            d_h["snapshot_dt"] = pd.to_datetime(d_h["snapshot_at"], utc=True, errors="coerce")
            d_agg = d_h.groupby("snapshot_dt", as_index=False).agg(
                protection_violations=("violations", lambda s: int(s.notna().sum()))
            )
            trend = trend.merge(d_agg, on="snapshot_dt", how="left")
        except Exception:
            pass

    trend["date_label"] = trend["snapshot_dt"].dt.strftime("%Y-%m-%d %H:%M")
    return trend.reset_index(drop=True)


def summarize(
    month: str,
    ident: Identities | None = None,
    subgroup: str | None = None,
    data_dir: Path = DATA_DIR,
    reports_dir: Path = REPORTS_DIR,
    history_dir: Path = PULSE_HISTORY_DIR,
) -> PulseSummary:
    """Load Pulse CI/CD data from the month's snapshot if present, else from `reports/`."""
    if snapshots.has(month, "pulse_pipelines", data_dir):
        source_kind = "snapshot"
        d = snapshots.snapshot_dir(month, data_dir)
        pipelines = _read_optional_csv(d / snapshots.DATASETS["pulse_pipelines"])
        jobs = _read_optional_csv(d / snapshots.DATASETS["pulse_jobs"])
        runners = _read_optional_csv(d / snapshots.DATASETS["pulse_runners"])
        open_mrs = _read_optional_csv(d / snapshots.DATASETS["pulse_mrs"])
        branches = _read_optional_csv(d / snapshots.DATASETS["pulse_branches"])
        drift = _read_optional_csv(d / snapshots.DATASETS["pulse_drift"])
    elif (reports_dir / "pipelines.csv").exists():
        source_kind = "reports_latest"
        pipelines = _read_optional_csv(reports_dir / "pipelines.csv")
        jobs = _read_optional_csv(reports_dir / "jobs.csv")
        runners = _read_optional_csv(reports_dir / "runners.csv")
        open_mrs = _read_optional_csv(reports_dir / "merge_requests.csv")
        branches = _read_optional_csv(reports_dir / "branches.csv")
        drift = _read_optional_csv(reports_dir / "protection_drift.csv")
    else:
        return PulseSummary(available=False, source_kind="none", as_of="")

    if pipelines.empty:
        return PulseSummary(available=False, source_kind="none", as_of="")

    for df in (pipelines, jobs, open_mrs, branches, drift):
        if not df.empty and "project_path" in df.columns:
            df["subgroup"] = df["project_path"].map(_subgroup_of)

    if subgroup:
        pipelines = pipelines[pipelines["subgroup"] == subgroup].copy()
        if not jobs.empty and "subgroup" in jobs.columns:
            jobs = jobs[jobs["subgroup"] == subgroup].copy()
        if not open_mrs.empty and "subgroup" in open_mrs.columns:
            open_mrs = open_mrs[open_mrs["subgroup"] == subgroup].copy()
        if not branches.empty and "subgroup" in branches.columns:
            branches = branches[branches["subgroup"] == subgroup].copy()
        if not drift.empty and "subgroup" in drift.columns:
            drift = drift[drift["subgroup"] == subgroup].copy()

    snap_dt = pd.to_datetime(pipelines.get("snapshot_at"), utc=True, errors="coerce").max()
    as_of = snap_dt.strftime("%Y-%m-%d") if pd.notna(snap_dt) else ""

    pipelines["last_run_dt"] = pd.to_datetime(pipelines.get("last_run_at"), utc=True, errors="coerce")
    ref_dt = snap_dt if pd.notna(snap_dt) else pd.Timestamp.now(tz="UTC")
    recent_cutoff = ref_dt - pd.Timedelta(days=7)

    total_projects = len(pipelines)
    with_pipes = pipelines[pipelines["category"] != "no_pipelines"]
    healthy_n = int((pipelines["category"] == "healthy").sum())
    unhealthy_df = pipelines[pipelines["category"] == "unhealthy"]
    recent_unhealthy_df = unhealthy_df[unhealthy_df["last_run_dt"] >= recent_cutoff]

    # Resolve open MR authors via identities when provided
    if not open_mrs.empty and "author" in open_mrs.columns:
        if ident is not None:
            open_mrs["author_person"] = [
                ident.classify(u, u)[1] if pd.notna(u) and str(u) else "" for u in open_mrs["author"]
            ]
        else:
            open_mrs["author_person"] = open_mrs["author"].fillna("")

    # Stage failure Pareto
    if not jobs.empty and {"stage", "sampled", "failures"}.issubset(jobs.columns):
        sp = (
            jobs.groupby("stage", as_index=False)
            .agg(
                sampled=("sampled", "sum"),
                failures=("failures", "sum"),
                projects=("project_path", "nunique"),
                avg_duration_s=("avg_duration_seconds", "mean"),
                avg_queue_s=("avg_queued_duration_seconds", "mean"),
                flaky_runs=("flaky_jobs", "sum") if "flaky_jobs" in jobs.columns else ("failures", lambda _: 0),
            )
        )
        sp = sp[sp["sampled"] > 0].copy()
        sp["failure_rate"] = (100.0 * sp["failures"] / sp["sampled"]).round(1)
        sp["failed_hours_est"] = (sp["failures"] * sp["avg_duration_s"].fillna(0) / 3600.0).round(2)
        sp = sp.sort_values("failures", ascending=False).reset_index(drop=True)
        tot_fail = max(sp["failures"].sum(), 1)
        sp["cum_failure_pct"] = (100.0 * sp["failures"].cumsum() / tot_fail).round(1)
    else:
        sp = pd.DataFrame(columns=["stage", "sampled", "failures", "projects", "avg_duration_s", "avg_queue_s", "flaky_runs", "failure_rate", "failed_hours_est", "cum_failure_pct"])

    stale_mrs = int(open_mrs["is_stale"].fillna(False).astype(bool).sum()) if not open_mrs.empty and "is_stale" in open_mrs else 0
    blocked_mrs = int(open_mrs["is_blocked"].fillna(False).astype(bool).sum()) if not open_mrs.empty and "is_blocked" in open_mrs else 0
    offline_runners = int(runners["status"].isin(["offline", "stale"]).sum()) if not runners.empty and "status" in runners else 0
    stale_branches = int(branches["is_stale"].fillna(False).astype(bool).sum()) if not branches.empty and "is_stale" in branches else 0
    merged_stale_branches = (
        int((branches["is_stale"].fillna(False).astype(bool) & branches["merged"].fillna(False).astype(bool)).sum())
        if not branches.empty and {"is_stale", "merged"}.issubset(branches.columns) else 0
    )
    drift_violations = (
        int((drift["violations"].notna() & (drift["violations"].astype(str).str.strip() != "")).sum())
        if not drift.empty and "violations" in drift else 0
    )
    flaky_total = int(jobs["flaky_jobs"].fillna(0).sum()) if not jobs.empty and "flaky_jobs" in jobs.columns else 0

    dur_s = with_pipes["last_duration_seconds"].dropna() if "last_duration_seconds" in with_pipes else pd.Series(dtype=float)
    q_s = with_pipes["last_queued_duration_seconds"].dropna() if "last_queued_duration_seconds" in with_pipes else pd.Series(dtype=float)

    metrics = {
        "total_projects": total_projects,
        "projects_with_pipelines": len(with_pipes),
        "healthy_projects": healthy_n,
        "healthy_pct": round(100.0 * healthy_n / len(with_pipes), 1) if len(with_pipes) else 0.0,
        "healthy_all_pct": round(100.0 * healthy_n / total_projects, 1) if total_projects else 0.0,
        "mean_success_rate": round(float(with_pipes["success_rate"].dropna().mean()), 1) if len(with_pipes) and with_pipes["success_rate"].notna().any() else 0.0,
        "unhealthy_projects": len(unhealthy_df),
        "recent_unhealthy_projects": len(recent_unhealthy_df),
        "median_duration_s": round(float(dur_s.median()), 1) if not dur_s.empty else 0.0,
        "p90_duration_s": round(float(dur_s.quantile(0.9)), 1) if not dur_s.empty else 0.0,
        "p90_queue_s": round(float(q_s.quantile(0.9)), 1) if not q_s.empty else 0.0,
        "open_mrs": len(open_mrs),
        "stale_mrs": stale_mrs,
        "blocked_mrs": blocked_mrs,
        "total_runners": len(runners),
        "offline_runners": offline_runners,
        "stale_branches": stale_branches,
        "merged_stale_branches": merged_stale_branches,
        "protection_violations": drift_violations,
        "flaky_jobs": flaky_total,
    }

    history_trends = _load_history_trends(history_dir) if not subgroup else pd.DataFrame()
    return PulseSummary(
        available=True,
        source_kind=source_kind,
        as_of=as_of,
        pipelines=pipelines,
        jobs=jobs,
        runners=runners,
        open_mrs=open_mrs,
        branches=branches,
        drift=drift,
        history_trends=history_trends,
        stage_pareto=sp,
        metrics=metrics,
    )
