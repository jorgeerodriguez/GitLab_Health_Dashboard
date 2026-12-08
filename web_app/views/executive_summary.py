"""Executive Summary: unified cross-domain health scorecard, trends, wins/carryover, and exports."""

from __future__ import annotations

import streamlit as st

from gitlab_web import metrics, report_html
from web_app import charts, common


def render(ctx: common.PortalContext) -> None:
    rep = metrics.build(ctx.month, sme_mode=ctx.sme_mode, subgroup=ctx.subgroup)

    scope_lbl = f" · Subgroup: `{ctx.subgroup}`" if ctx.subgroup else ""
    st.title(f"Executive Report · {ctx.month}")
    src = "  ·  ".join(f"**{k.upper()}** as of {v or '?'}" for k, v in rep.sources.items())
    st.caption(f"{src}   |   {'Named view (leadership)' if ctx.named else 'Team view (anonymized)'}{scope_lbl}")

    if not rep.kpis:
        st.info("This snapshot has no data yet. Open **Snapshots & Admin** to collect or import data.")
        return

    # Domain KPI rows with inline Plotly sparklines
    domain_titles = [
        ("SME", "Contributors, Review Depth & Bus-Factor Resilience"),
        ("CICD", "CI/CD Pipeline Reliability & Repo Hygiene"),
        ("IAM", "GCP IAM Governance & Change Velocity"),
        ("SA", "Service Accounts, Tokens & Credential Security"),
    ]
    for area, heading in domain_titles:
        ks = [k for k in rep.kpis if k.area == area]
        if not ks:
            continue
        st.subheader(heading)
        cols = st.columns(len(ks))
        for col, k in zip(cols, ks):
            common.kpi_card(col, k, show_sparkline=True)

    # Executive Visual Trajectory Row
    v_cols = st.columns(2)
    if rep.sme is not None and not rep.sme.monthly_activity.empty:
        with v_cols[0]:
            with st.container(border=True):
                st.plotly_chart(
                    charts.monthly_activity_chart(rep.sme.monthly_activity),
                    width="stretch",
                )
    elif rep.pulse is not None and not rep.pulse.history_trends.empty:
        with v_cols[0]:
            with st.container(border=True):
                st.plotly_chart(
                    charts.pulse_history_chart(rep.pulse.history_trends),
                    width="stretch",
                )

    if rep.iam is not None and not rep.iam.monthly_grants.empty:
        with v_cols[1]:
            with st.container(border=True):
                st.plotly_chart(
                    charts.iam_net_privilege_chart(rep.iam.monthly_grants),
                    width="stretch",
                )
    elif rep.pulse is not None and not rep.pulse.history_trends.empty:
        with v_cols[1]:
            with st.container(border=True):
                st.plotly_chart(
                    charts.pulse_history_chart(rep.pulse.history_trends),
                    width="stretch",
                )

    # What Changed + Wins vs Carryover
    st.subheader("What changed & remediation progress")
    rem = rep.remediation
    if rem:
        rc1, rc2, rc3, rc4 = st.columns(4)
        rc1.metric("Single-Owner Resolved ✅", len(rem.get("resolved_single_owner", [])))
        rc2.metric("Single-Owner Carryover", rem.get("carryover_single_owner_count", 0))
        rc3.metric("Unapproved-Merge Resolved ✅", len(rem.get("resolved_no_approval", [])))
        rc4.metric("Unapproved-Merge Carryover", rem.get("carryover_no_approval_count", 0))

    changes = metrics.what_changed(rep)
    if changes:
        with st.expander("Detailed KPI deltas vs. prior snapshot", expanded=True):
            for line in changes:
                st.markdown(f"- {line}")
    else:
        st.caption("No earlier snapshot available for delta comparison yet.")

    # Findings & Recommended Actions
    st.subheader("Prioritized findings")
    sev_filter = st.segmented_control(
        "Filter severity",
        options=["All", "High 🔴", "Medium 🟠", "Info 🔵"],
        default="All",
        key="exec_sev_filter",
    )
    sev_map = {"High 🔴": "high", "Medium 🟠": "medium", "Info 🔵": "info"}
    target_sev = sev_map.get(sev_filter or "All")
    icon = {"high": "🔴", "medium": "🟠", "info": "🔵"}

    shown_findings = [f for f in rep.findings if target_sev is None or f.severity == target_sev]
    for f in shown_findings:
        with st.container(border=True):
            st.markdown(f"**{icon[f.severity]} {f.title}** · `{f.area}`")
            st.write(f.text(ctx.named))
            act = f.action(ctx.named)
            if act:
                st.caption(f"**Action:** {act}")

    st.divider()
    st.subheader("Export board-ready reports")
    st.caption(
        "Self-contained HTML reports include inline SVG trend charts and print-optimized CSS "
        "(*Browser → Print → Save as PDF*)."
    )
    sub_slug = f"_{ctx.subgroup.replace('/', '_')}" if ctx.subgroup else ""
    e1, e2, e3 = st.columns(3)
    e1.download_button(
        "⬇ Team HTML Report (Anonymized)",
        report_html.render(rep, False),
        file_name=f"gitlab_executive_report_{ctx.month}{sub_slug}_team.html",
        mime="text/html",
        width="stretch",
    )
    e2.download_button(
        "⬇ Leadership HTML Report (Named)",
        report_html.render(rep, True),
        file_name=f"gitlab_executive_report_{ctx.month}{sub_slug}_named.html",
        mime="text/html",
        width="stretch",
        disabled=not ctx.named,
        help="Switch sidebar to Named view to unlock the named export." if not ctx.named else None,
    )
    digest_md = (
        report_html.render_markdown_digest(rep, named=ctx.named)
        if hasattr(report_html, "render_markdown_digest")
        else "\n".join(f"- {x}" for x in changes)
    )
    e3.download_button(
        f"⬇ Markdown / Slack Digest ({'Named' if ctx.named else 'Team'})",
        digest_md,
        file_name=f"gitlab_digest_{ctx.month}{sub_slug}_{'named' if ctx.named else 'team'}.md",
        mime="text/markdown",
        width="stretch",
    )

    with st.expander("Methodology & metric definitions"):
        st.markdown(
            "- **Full Cache vs. Top-5 CSV**: By default, SME metrics are computed from `sme_cache.json` after merging aliases in "
            "`data/identities.toml` and excluding bots/outside accounts (eliminating Top-5 per-project truncation).\n"
            "- **Flow vs. Posture KPIs**: Hover any KPI's `ⓘ` icon to see whether it measures **Flow** (activity strictly within the "
            "snapshot period) or **Posture** (current structural risk such as single-owner repos, policy drift, or active token exposures).\n"
            "- **CHAOSS Bus Factor**: Minimum number of contributors accounting for ≥50% of decayed project expertise; **Single-owner** "
            "flags ≥70% concentration in one person."
        )
