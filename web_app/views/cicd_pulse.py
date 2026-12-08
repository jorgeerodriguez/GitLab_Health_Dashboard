"""CI/CD & Repo Hygiene (GitLab Pulse): interactive pipelines, stage Pareto, runners, MRs, and branch drift."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from gitlab_web import metrics
from web_app import charts, common


def render(ctx: common.PortalContext) -> None:
    p = metrics.pulse_summary(ctx.month, subgroup=ctx.subgroup)
    st.title(f"CI/CD & Repo Hygiene · {ctx.month}")

    if not p.available:
        st.info("No GitLab Pulse CI/CD data found yet. Run `python GitLab_Pulse.py` or collect Pulse from **Snapshots & Admin**.")
        return

    src_badge = "Snapshot archive" if p.source_kind == "snapshot" else f"Latest local Pulse store (as of {p.as_of})"
    st.caption(f"Source: **{src_badge}**" + (f"  ·  Subgroup: `{ctx.subgroup}`" if ctx.subgroup else ""))

    m = p.metrics
    r1 = st.columns(5)
    r1[0].metric("Projects Scanned", f"{m['total_projects']:,}", help="Active non-archived projects.")
    r1[1].metric("Healthy Pipelines", f"{m['healthy_pct']:.1f}%", help=f"{m['healthy_projects']} of {m['projects_with_pipelines']} repos with pipelines.")
    r1[2].metric("Unhealthy (Last 7d)", f"{m['recent_unhealthy_projects']:,}", help=f"{m['unhealthy_projects']} unhealthy across all history.")
    r1[3].metric("p90 Pipeline Duration", f"{m['p90_duration_s'] / 60:.1f}m", help=f"Median: {m['median_duration_s'] / 60:.1f}m · p90 Queue: {m['p90_queue_s']:.0f}s")
    r1[4].metric("Branch Policy Drift", f"{m['protection_violations']:,}", help="Default branches violating protection or approval policy.")

    t_pipe, t_jobs, t_run, t_hyg = st.tabs([
        "Pipeline Reliability & Trends",
        "Stage Failures & Flaky Jobs",
        "Runner Fleet & Queueing",
        "Open MRs & Branch Hygiene",
    ])

    with t_pipe:
        c1, c2 = st.columns(2)
        with c1:
            with st.container(border=True):
                st.plotly_chart(charts.pulse_history_chart(p.history_trends), width="stretch")
        with c2:
            with st.container(border=True):
                st.plotly_chart(charts.pulse_pipeline_matrix_chart(p.pipelines), width="stretch")

        st.subheader("Unhealthy repositories triage")
        only_recent = st.checkbox("Only show repositories active in the last 7 days", value=True, key="pulse_recent_only")
        unhealthy = p.pipelines[p.pipelines["category"] == "unhealthy"].copy()
        if only_recent and "last_run_dt" in unhealthy.columns and not unhealthy.empty:
            snap_max = p.pipelines["last_run_dt"].max()
            if pd.notna(snap_max):
                unhealthy = unhealthy[unhealthy["last_run_dt"] >= snap_max - pd.Timedelta(days=7)]
        unhealthy = unhealthy.sort_values(["success_rate", "last_run_at"], ascending=[True, False])
        show_cols = [c for c in ["project_path", "success_rate", "last_status", "last_duration_seconds", "reason", "last_run_at", "web_url"] if c in unhealthy.columns]
        st.dataframe(
            unhealthy[show_cols],
            hide_index=True,
            width="stretch",
            column_config={
                "project_path": st.column_config.TextColumn("Project", width="large"),
                "success_rate": st.column_config.ProgressColumn("Success Rate", min_value=0, max_value=100, format="%.1f%%"),
                "last_status": st.column_config.TextColumn("Latest Status"),
                "last_duration_seconds": st.column_config.NumberColumn("Duration (s)", format="%.0f s"),
                "reason": st.column_config.TextColumn("Classification Reason", width="medium"),
                "last_run_at": st.column_config.TextColumn("Last Run"),
                "web_url": st.column_config.LinkColumn("GitLab", display_text="Open Repo"),
            },
        )

    with t_jobs:
        with st.container(border=True):
            st.plotly_chart(charts.pulse_stage_pareto_chart(p.stage_pareto), width="stretch")
        st.subheader("Stage failure & queue-time breakdown")
        st.dataframe(
            p.stage_pareto,
            hide_index=True,
            width="stretch",
            column_config={
                "stage": st.column_config.TextColumn("CI Stage"),
                "failure_rate": st.column_config.ProgressColumn("Failure Rate", min_value=0, max_value=100, format="%.1f%%"),
                "cum_failure_pct": st.column_config.NumberColumn("Cumulative Failures", format="%.1f%%"),
                "failed_hours_est": st.column_config.NumberColumn("Est. Failed CI Hours", format="%.1f h"),
                "avg_duration_s": st.column_config.NumberColumn("Avg Duration", format="%.1f s"),
                "avg_queue_s": st.column_config.NumberColumn("Avg Queue Time", format="%.1f s"),
                "flaky_runs": st.column_config.NumberColumn("Flaky Retries"),
            },
        )
        if not p.jobs.empty:
            st.subheader("Worst failing project × stage combinations")
            worst_jobs = p.jobs[p.jobs["failures"] > 0].sort_values(["failures", "failure_rate"], ascending=False).head(40)
            j_cols = [c for c in ["project_path", "stage", "sampled", "failures", "failure_rate", "flaky_jobs", "top_failing_job", "avg_duration_seconds", "avg_queued_duration_seconds"] if c in worst_jobs.columns]
            st.dataframe(
                worst_jobs[j_cols],
                hide_index=True,
                width="stretch",
                column_config={
                    "failure_rate": st.column_config.ProgressColumn("Failure Rate", min_value=0, max_value=100, format="%.1f%%"),
                    "avg_duration_seconds": st.column_config.NumberColumn("Avg Duration", format="%.1f s"),
                    "avg_queued_duration_seconds": st.column_config.NumberColumn("Avg Queue", format="%.1f s"),
                },
            )

    with t_run:
        rc = st.columns(4)
        rc[0].metric("On-Prem / Group Runners", m["total_runners"])
        rc[1].metric("Offline / Stale", m["offline_runners"])
        online_n = int((p.runners["status"] == "online").sum()) if not p.runners.empty and "status" in p.runners else 0
        paused_n = int(p.runners["paused"].fillna(False).astype(bool).sum()) if not p.runners.empty and "paused" in p.runners else 0
        rc[2].metric("Online", online_n)
        rc[3].metric("Paused", paused_n)

        if p.runners.empty:
            st.info("No runner records available in this snapshot.")
        else:
            r_view = p.runners.sort_values(["status", "avg_queued_duration_seconds"], ascending=[True, False])
            r_cols = [c for c in ["runner_id", "description", "status", "paused", "runner_type", "avg_queued_duration_seconds", "contacted_at", "tags"] if c in r_view.columns]
            st.dataframe(
                r_view[r_cols],
                hide_index=True,
                width="stretch",
                column_config={
                    "avg_queued_duration_seconds": st.column_config.NumberColumn("Avg Queue (s)", format="%.1f s"),
                },
            )

    with t_hyg:
        hc = st.columns(4)
        hc[0].metric("Open MRs", m["open_mrs"])
        hc[1].metric("Stale Open MRs (≥14d)", m["stale_mrs"])
        hc[2].metric("Blocked Open MRs", m["blocked_mrs"])
        hc[3].metric("Merged Uncleaned Branches", f"{m['merged_stale_branches']:,}", help=f"Out of {m['stale_branches']:,} total stale branches (≥90d).")

        st.subheader("Stale & blocked open merge requests")
        if p.open_mrs.empty:
            st.success("No open merge requests.")
        else:
            mrs_df = p.open_mrs.copy().sort_values("age_days", ascending=False)
            # Strictly exclude author columns in Team view
            mr_cols = ["project_path", "mr_iid", "title", "age_days", "is_stale", "is_blocked", "detailed_merge_status"]
            if ctx.named and "author_person" in mrs_df.columns:
                mr_cols.insert(3, "author_person")
            if "web_url" in mrs_df.columns:
                mr_cols.append("web_url")
            mr_cols = [c for c in mr_cols if c in mrs_df.columns]
            st.dataframe(
                mrs_df[mr_cols].head(100),
                hide_index=True,
                width="stretch",
                column_config={
                    "author_person": st.column_config.TextColumn("Author"),
                    "age_days": st.column_config.NumberColumn("Idle Days", format="%d d"),
                    "web_url": st.column_config.LinkColumn("MR Link", display_text="Open MR"),
                },
            )

        col_d, col_b = st.columns(2)
        with col_d:
            st.subheader(f"Default-branch policy drift ({m['protection_violations']})")
            drift_bad = p.drift[p.drift["violations"].notna() & (p.drift["violations"].astype(str).str.strip() != "")] if not p.drift.empty else p.drift
            d_cols = [c for c in ["project_path", "default_branch", "violations"] if c in drift_bad.columns]
            st.dataframe(drift_bad[d_cols], hide_index=True, width="stretch")

        with col_b:
            st.subheader("Top repositories by stale branches (≥90d)")
            if not p.branches.empty and "is_stale" in p.branches.columns:
                sb = (
                    p.branches[p.branches["is_stale"].fillna(False).astype(bool)]
                    .groupby("project_path", as_index=False)
                    .agg(
                        stale_branches=("branch", "size"),
                        already_merged=("merged", lambda s: int(s.fillna(False).astype(bool).sum())),
                    )
                    .sort_values("stale_branches", ascending=False)
                    .head(25)
                )
                st.dataframe(sb, hide_index=True, width="stretch")
