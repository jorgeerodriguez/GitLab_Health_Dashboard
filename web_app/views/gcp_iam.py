"""GCP IAM Governance: snapshot-bound Sankey flows, net privilege delta, self-service candidates, and Team-safe triage."""

from __future__ import annotations

import streamlit as st

from gitlab_web import metrics, sa, snapshots
from gitlab_web.paths import IAM_PROPOSAL_HTML
from web_app import charts, common


def render(ctx: common.PortalContext) -> None:
    st.title(f"GCP IAM Governance · {ctx.month}")
    if not snapshots.has(ctx.month, "iam_mrs"):
        st.info(f"No GCP IAM dataset in snapshot {ctx.month}.")
        return

    rep = metrics.build(ctx.month, sme_mode=ctx.sme_mode, subgroup=ctx.subgroup)
    s = metrics.iam_summary(ctx.month)
    m = s.metrics

    st.caption(
        f"Snapshot IAM export as of **{s.as_of}** · Cohort month: **{m['cohort_month']}** · "
        f"Compared with: **{rep.previous.get('iam_mrs') or 'no earlier snapshot'}**"
    )

    ks = [k for k in rep.kpis if k.area == "IAM"]
    if ks:
        cols = st.columns(len(ks))
        for col, k in zip(cols, ks):
            common.kpi_card(col, k, show_sparkline=True)

    if m["unresolved_grant_rate"] > 5:
        st.caption(
            f"ℹ️ Diff parser coverage note: {100 - m['unresolved_grant_rate']:.0f}% of grant rows resolved both role and principal; "
            f"{m['unresolved_grant_rate']:.0f}% fell outside 3-line diff context in historical runs (new collections use full-file HCL2/YAML fallback)."
        )

    t_flow, t_triage, t_prop, t_find = st.tabs([
        "Access Flows & Velocity",
        "Self-Service & Risk Triage",
        "OPA/Rego Self-Service Proposal",
        "IAM Findings",
    ])

    with t_flow:
        with st.container(border=True):
            st.plotly_chart(charts.iam_sankey_chart(s.sankey), width="stretch")

        c1, c2 = st.columns(2)
        with c1:
            with st.container(border=True):
                st.plotly_chart(charts.iam_net_privilege_chart(s.monthly_grants), width="stretch")
        with c2:
            with st.container(border=True):
                st.plotly_chart(charts.iam_lead_time_boxplot(s.mrs), width="stretch")

    with t_triage:
        st.subheader("Top repeated grant patterns (OPA/Rego self-service candidates)")
        st.dataframe(
            s.self_service_candidates.head(25),
            hide_index=True,
            width="stretch",
            column_config={
                "role": st.column_config.TextColumn("GCP Role", width="large"),
                "member_type": st.column_config.TextColumn("Principal Type"),
                "risk_tier": st.column_config.TextColumn("Risk Tier"),
                "grants": st.column_config.NumberColumn("Grants Added"),
                "mrs": st.column_config.NumberColumn("Distinct MRs"),
                "repos": st.column_config.NumberColumn("Repos"),
                "auto_merge_ready": st.column_config.CheckboxColumn("Policy Auto-Merge Candidate"),
            },
        )

        col_hr, col_ug = st.columns(2)
        added = s.grants[s.grants["action"] == "added"].copy()
        if not ctx.named:
            added["member_display"] = [
                sa.mask_identity_for_team(mem, mt) for mem, mt in zip(added["member"], added["member_type"])
            ]
        else:
            added["member_display"] = added["member"]

        with col_hr:
            hr = added[added["risk_tier"] == "high"].drop_duplicates(["url", "role", "member"]).sort_values("created_at", ascending=False)
            st.subheader(f"High-risk grants added ({len(hr)})")
            hr_view = hr[["created_at", "repo", "env", "role", "member_display", "url"]].head(50).copy()
            hr_view["created_at"] = hr_view["created_at"].astype(str).str[:10]
            st.dataframe(
                hr_view,
                hide_index=True,
                width="stretch",
                column_config={
                    "created_at": st.column_config.TextColumn("Date"),
                    "repo": st.column_config.TextColumn("Repo"),
                    "env": st.column_config.TextColumn("Env"),
                    "role": st.column_config.TextColumn("High-Risk Role"),
                    "member_display": st.column_config.TextColumn("Principal"),
                    "url": st.column_config.LinkColumn("MR", display_text="Open"),
                },
            )

        with col_ug:
            ug = added[added["member_type"] == "user"].drop_duplicates(["url", "role", "member"]).sort_values("created_at", ascending=False)
            st.subheader(f"Direct `user:` bindings ({len(ug)})")
            ug_view = ug[["created_at", "repo", "env", "role", "member_display", "url"]].head(50).copy()
            ug_view["created_at"] = ug_view["created_at"].astype(str).str[:10]
            st.dataframe(
                ug_view,
                hide_index=True,
                width="stretch",
                column_config={
                    "created_at": st.column_config.TextColumn("Date"),
                    "repo": st.column_config.TextColumn("Repo"),
                    "env": st.column_config.TextColumn("Env"),
                    "role": st.column_config.TextColumn("Role"),
                    "member_display": st.column_config.TextColumn("User (Redacted in Team View)" if not ctx.named else "User"),
                    "url": st.column_config.LinkColumn("MR", display_text="Open"),
                },
            )

        st.subheader("Closed / abandoned IAM merge requests")
        closed = s.mrs[s.mrs["state"] == "closed"].sort_values("created_at", ascending=False).copy()
        closed["created_date"] = closed["created_at"].astype(str).str[:10]
        c_cols = ["created_date", "repo", "env", "iid", "title", "review_comments", "url"]
        if ctx.named:
            c_cols.insert(5, "author_person")
        c_cols = [c for c in c_cols if c in closed.columns]
        st.dataframe(
            closed[c_cols].head(40),
            hide_index=True,
            width="stretch",
            column_config={
                "created_date": st.column_config.TextColumn("Opened"),
                "author_person": st.column_config.TextColumn("Author"),
                "review_comments": st.column_config.NumberColumn("Comments"),
                "url": st.column_config.LinkColumn("MR", display_text="Open"),
            },
        )

    with t_prop:
        if IAM_PROPOSAL_HTML.exists():
            st.caption(
                "Architecture reference for OPA/Rego guardrails & Terraform workload archetypes. "
                + ("Personal `user:` email examples are masked in Team view." if not ctx.named else "")
            )
            raw_html = IAM_PROPOSAL_HTML.read_text(encoding="utf-8", errors="replace")
            safe_html = raw_html if ctx.named else common.redact_html_emails(raw_html)
            st.iframe(safe_html, height=880)
        else:
            st.info(f"`{IAM_PROPOSAL_HTML.name}` not found in `reports/iam/`.")

    with t_find:
        for f in rep.findings:
            if f.area == "IAM":
                with st.container(border=True):
                    st.markdown(f"**{f.title}**")
                    st.write(f.text(ctx.named))
                    if f.action(ctx.named):
                        st.caption(f"**Recommended action:** {f.action(ctx.named)}")
