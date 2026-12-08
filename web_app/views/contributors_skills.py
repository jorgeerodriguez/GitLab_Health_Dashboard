"""Contributors, Ownership & Skills: bus-factor quadrant, review concentration, skill archetypes, and scorecards."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from gitlab_web import metrics, sme, snapshots
from gitlab_web.identities import load_identities
from gitlab_web.paths import IDENTITIES_FILE
from web_app import charts, common


def render(ctx: common.PortalContext) -> None:
    st.title(f"Contributors, Ownership & Skills · {ctx.month}")
    if not snapshots.has_sme(ctx.month):
        st.info(f"No SME data in snapshot {ctx.month}.")
        return

    s = metrics.sme_summary(ctx.month, mode=ctx.sme_mode)
    projects_df = s.projects.copy()
    if ctx.subgroup and "subgroup" in projects_df.columns:
        projects_df = projects_df[projects_df["subgroup"] == ctx.subgroup].copy()

    m = s.metrics
    mode_note = (
        "Full `sme_cache.json` (all contributors, aliases merged prior to scoring)"
        if m.get("source_mode") == "cache"
        else "Legacy Top-5 `sme_report.csv` (minimum floor)"
    )
    st.caption(f"Mode: **{mode_note}** · Bots & outside accounts excluded." + (f" · Subgroup: `{ctx.subgroup}`" if ctx.subgroup else ""))

    kcols = st.columns(6)
    kcols[0].metric("Active Contributors", f"{m['people']:,}")
    kcols[1].metric("Projects", f"{len(projects_df):,}")
    kcols[2].metric("MRs Merged (12M)", f"{m['mrs_merged']:,.0f}", help=f"Snapshot month ({ctx.month}): {m.get('month_mrs_merged', 0):,.0f}")
    kcols[3].metric("Human Approvals", f"{m['approvals']:,.0f}", help=f"Review Gini: {m.get('review_gini', 0):.2f}")
    kcols[4].metric("Comments / 100 Appr.", f"{m['comments_per_100_approvals']:.1f}", help=f"Human comments: {m['review_comments']:,.0f} (+{m['bot_comments']:,.0f} bot comments)")
    kcols[5].metric("Bus Factor = 1 Repos", f"{m.get('bus_factor_1_projects', m['single_owner_projects']):,}", help=f"≥70% single-owner: {m['single_owner_projects']} ({m.get('active_single_owner_projects', 0)} active ≤90d)")

    t_own, t_rev, t_skill, t_people = st.tabs([
        "Ownership & Bus-Factor Risk",
        "Review Depth & Concentration",
        "Skills & Team Archetypes",
        "Contributor Resilience" + ("" if ctx.named else " (Named Only)"),
    ])

    with t_own:
        with st.container(border=True):
            st.plotly_chart(
                charts.ownership_quadrant_chart(projects_df, named=ctx.named, single_threshold=sme.SINGLE_OWNER_SHARE, stale_days=sme.STALE_DAYS),
                width="stretch",
            )

        single_df = projects_df[projects_df["owner_share"].fillna(0) >= sme.SINGLE_OWNER_SHARE].sort_values("owner_share", ascending=False).copy()
        st.subheader(f"Single-owner repositories ({len(single_df)})")
        so_cols = ["short", "owner_share", "bus_factor", "contributors", "mrs", "approvals", "last_active_days"]
        if ctx.named:
            so_cols.insert(1, "owner")
            if "second_owner" in single_df.columns:
                so_cols.insert(3, "second_owner")
        if "web_url" in single_df.columns:
            so_cols.append("web_url")
        so_cols = [c for c in so_cols if c in single_df.columns]
        st.dataframe(
            single_df[so_cols],
            hide_index=True,
            width="stretch",
            column_config={
                "short": st.column_config.TextColumn("Project"),
                "owner": st.column_config.TextColumn("Primary Maintainer"),
                "owner_share": st.column_config.ProgressColumn("Top Owner Share", min_value=0, max_value=100, format="%.1f%%"),
                "second_owner": st.column_config.TextColumn("Next Maintainer"),
                "bus_factor": st.column_config.NumberColumn("Bus Factor"),
                "mrs": st.column_config.NumberColumn("MRs", format="%.0f"),
                "approvals": st.column_config.NumberColumn("Approvals", format="%.0f"),
                "last_active_days": st.column_config.NumberColumn("Days Idle", format="%.0f d"),
                "web_url": st.column_config.LinkColumn("GitLab", display_text="Open"),
            },
        )

        c_na, c_st = st.columns(2)
        with c_na:
            na_df = projects_df[(projects_df["mrs"] > 0) & (projects_df["approvals"] == 0)].sort_values("mrs", ascending=False)
            st.subheader(f"Merging without approval ({len(na_df)})")
            na_cols = [c for c in ["short", "mrs", "commits", "last_active_days", "web_url"] if c in na_df.columns]
            st.dataframe(
                na_df[na_cols],
                hide_index=True,
                width="stretch",
                column_config={
                    "short": st.column_config.TextColumn("Project"),
                    "mrs": st.column_config.NumberColumn("Merged MRs", format="%.0f"),
                    "last_active_days": st.column_config.NumberColumn("Days Idle", format="%.0f d"),
                    "web_url": st.column_config.LinkColumn("GitLab", display_text="Open"),
                },
            )
        with c_st:
            st_df = projects_df[projects_df["last_active_days"].fillna(-1) > sme.STALE_DAYS].sort_values("last_active_days", ascending=False)
            st.subheader(f"Stale projects, >{sme.STALE_DAYS}d ({len(st_df)})")
            st_cols = [c for c in ["short", "last_active_days", "mrs", "web_url"] if c in st_df.columns]
            st.dataframe(
                st_df[st_cols],
                hide_index=True,
                width="stretch",
                column_config={
                    "short": st.column_config.TextColumn("Project"),
                    "last_active_days": st.column_config.NumberColumn("Days Idle", format="%.0f d"),
                    "web_url": st.column_config.LinkColumn("GitLab", display_text="Open"),
                },
            )

    with t_rev:
        r_left, r_right = st.columns(2)
        with r_left:
            with st.container(border=True):
                st.plotly_chart(
                    charts.lorenz_gini_chart(s.lorenz, m.get("review_gini", 0.0), m.get("mr_gini", 0.0)),
                    width="stretch",
                )
        with r_right:
            with st.container(border=True):
                if not s.monthly_activity.empty:
                    st.plotly_chart(charts.monthly_activity_chart(s.monthly_activity), width="stretch")
                else:
                    dist = s.scorecard.sort_values("approvals", ascending=False).reset_index(drop=True)
                    dist["rank_lbl"] = [f"#{i + 1}" for i in dist.index]
                    st.bar_chart(dist.set_index("rank_lbl")["approvals"].head(20), color=common.BRAND, height=340)

        depth_df = pd.DataFrame({
            "Indicator": [
                "Human approvals (12M)",
                "Human substantive review comments",
                "Comments per 100 approvals",
                "Share of comments written by top 2 reviewers",
                f"Approvers (≥{sme.NO_COMMENT_MIN_APPROVALS} approvals) with 0 comments",
                f"High-volume authors (≥{sme.HEAVY_SHIPPER_MIN_MRS} MRs) with <{sme.HEAVY_SHIPPER_MAX_APPROVALS_PER_MR} approvals/MR",
                "Review concentration (Gini, 0=equal, 1=single bottleneck)",
            ],
            "Value": [
                f"{m['approvals']:,.0f}",
                f"{m['review_comments']:,.0f}",
                f"{m['comments_per_100_approvals']:.1f}",
                f"{m['top2_comment_share']:.1f}%",
                str(m["no_comment_approvers"]),
                str(m["heavy_shippers"]),
                f"{m.get('review_gini', 0.0):.2f}",
            ],
        })
        st.dataframe(depth_df, hide_index=True, width="stretch")

    with t_skill:
        if not s.skill_clusters.empty:
            with st.container(border=True):
                st.plotly_chart(charts.skill_heatmap_chart(s.skill_clusters, named=ctx.named), width="stretch")

        st.subheader("Topic domain leaders & bus factor")
        if not s.topic_summary.empty:
            ts = s.topic_summary.copy()
            if ctx.named:
                t_view = ts[["topic", "contributors", "bus_factor", "#1", "#2", "#3"]]
            else:
                t_view = ts[["topic", "contributors", "bus_factor", "team_#1", "team_#2", "team_#3"]].rename(
                    columns={"team_#1": "#1 Share", "team_#2": "#2 Share", "team_#3": "#3 Share"}
                )
            st.dataframe(
                t_view,
                hide_index=True,
                width="stretch",
                column_config={
                    "topic": st.column_config.TextColumn("Technology / Topic"),
                    "contributors": st.column_config.NumberColumn("Active Contributors"),
                    "bus_factor": st.column_config.NumberColumn("CHAOSS Bus Factor"),
                },
            )
        elif snapshots.has(ctx.month, "sme"):
            st.dataframe(
                sme.topic_leaders(snapshots.read(ctx.month, "sme"), load_identities(IDENTITIES_FILE), named=ctx.named),
                hide_index=True,
                width="stretch",
            )

    with t_people:
        if not ctx.named:
            st.info(
                "🔒 Individual contributor scorecards are hidden in **Team view** to prevent stack-ranking and protect privacy. "
                "Switch **Audience mode** in the sidebar to **Named view (leadership)** to inspect per-person workload and bus-factor assignments."
            )
        else:
            st.caption(
                "Use contributor metrics to balance review load, identify mentorship/pairing opportunities, and mitigate key-person risk — "
                "never as isolated output quotas."
            )
            sc = s.scorecard.copy()
            q_str = st.text_input("Filter contributor by name", key="sme_person_search")
            if q_str:
                sc = sc[sc["person"].str.contains(q_str, case=False, na=False)]
            cols = [
                c for c in [
                    "person", "projects", "rank1_projects", "codeowner_projects",
                    "mrs", "approvals", "review_comments", "approvals_per_mr",
                    "comments_per_approval", "months_active", "last_active_days",
                ]
                if c in sc.columns
            ]
            st.dataframe(
                sc[cols].round(2),
                hide_index=True,
                width="stretch",
                column_config={
                    "person": st.column_config.TextColumn("Contributor"),
                    "projects": st.column_config.NumberColumn("Repos Touched"),
                    "rank1_projects": st.column_config.NumberColumn("#1 Maintainer On"),
                    "codeowner_projects": st.column_config.NumberColumn("CODEOWNER On"),
                    "mrs": st.column_config.NumberColumn("MRs Merged", format="%.0f"),
                    "approvals": st.column_config.NumberColumn("Approvals Given", format="%.0f"),
                    "review_comments": st.column_config.NumberColumn("Review Comments", format="%.0f"),
                    "approvals_per_mr": st.column_config.NumberColumn("Approvals / MR", format="%.2f"),
                    "comments_per_approval": st.column_config.NumberColumn("Comments / Approval", format="%.2f"),
                    "months_active": st.column_config.NumberColumn("Active Months"),
                    "last_active_days": st.column_config.NumberColumn("Last Active", format="%.0f d"),
                },
            )
