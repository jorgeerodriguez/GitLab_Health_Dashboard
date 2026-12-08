"""Service Accounts, Access Tokens & Credentials: XSS-safe interactive explorer, presets, and expiry queue."""

from __future__ import annotations

import streamlit as st

from gitlab_web import metrics, sa
from web_app import charts, common


def render(ctx: common.PortalContext) -> None:
    s = metrics.sa_summary(ctx.month, subgroup=ctx.subgroup)
    st.title(f"Service Accounts & Credentials · {ctx.month}")

    if not s.available:
        st.info("No Service Account inventory found yet. Run `python GitLab_Service_Accounts.py` or trigger an SA scan on **Snapshots & Admin**.")
        return

    src_badge = "Snapshot archive" if s.source_kind == "snapshot" else f"Latest local inventory (as of {s.as_of})"
    st.caption(f"Source: **{src_badge}**" + (f" · Subgroup: `{ctx.subgroup}`" if ctx.subgroup else ""))

    m = s.metrics
    k = st.columns(6)
    k[0].metric("Critical Exposures", f"{m['critical_findings']:,}", help="Committed GCP service account JSON keys.")
    k[1].metric("High Severity", f"{m['high_findings']:,}", help="SA keys in CI vars, AWS access keys, or admin-scoped tokens.")
    k[2].metric("Expiring ≤30d", f"{m['expiring_30d_tokens']:,}", help="Active access/deploy tokens expiring within 30 days.")
    k[3].metric("Non-Expiring Tokens", f"{m['non_expiring_tokens']:,}", help="Active tokens with no expiration date.")
    k[4].metric("Unmasked Cred Vars", f"{m['unmasked_ci_vars']:,}", help="CI/CD variables matching credential patterns with masked=false.")
    k[5].metric("Unique Identities", f"{m['unique_identities']:,}", help=f"Across {m['unique_scopes']:,} groups/projects ({m['total_findings']:,} total occurrences).")

    t_exp, t_rot = st.tabs([
        "Findings Explorer & Team Presets",
        "Token Expiration & CI Variable Hygiene",
    ])

    df = s.findings.copy()
    if not ctx.named:
        df["identity_display"] = [
            sa.mask_identity_for_team(ident_val, itype)
            for ident_val, itype in zip(df["identity"], df["identity_type"])
        ]
    else:
        df["identity_display"] = df["identity"]

    with t_exp:
        c_chart, c_roots = st.columns([3, 2])
        with c_chart:
            with st.container(border=True):
                st.plotly_chart(charts.sa_type_severity_chart(s.by_type), width="stretch")
        with c_roots:
            with st.container(border=True):
                st.markdown("**Top scopes by critical/high findings**")
                st.dataframe(
                    s.by_root.head(12),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "scope_path_root": st.column_config.TextColumn("Root Scope"),
                        "critical_or_high": st.column_config.NumberColumn("Crit/High"),
                        "findings": st.column_config.NumberColumn("Total"),
                        "unique_identities": st.column_config.NumberColumn("Identities"),
                    },
                )

        # Saved Team Filter Presets & Interactive Filter Panel
        presets = sa.load_presets()
        preset_names = sorted(presets.keys())
        scope_choices = sorted(x for x in df["scope"].unique() if x)
        cat_choices = sorted(x for x in df["category"].unique() if x)
        sev_choices = [x for x in sa.SEVERITY_ORDER if x in set(df["severity"])]
        root_choices = sorted(x for x in df["scope_path_root"].unique() if x)

        with st.expander("Filters & saved team presets", expanded=True):
            p_col1, p_col2, p_col3 = st.columns([2, 2, 2])
            chosen_preset = p_col1.selectbox("Load team preset", ["(none)"] + preset_names, key="sa_preset_sel")
            preset_data = presets.get(chosen_preset, {}) if chosen_preset != "(none)" else {}

            default_scopes = [x for x in preset_data.get("scopes", scope_choices) if x in scope_choices] or scope_choices
            default_cats = [x for x in preset_data.get("categories", cat_choices) if x in cat_choices] or cat_choices
            default_sevs = [x for x in preset_data.get("severity", sev_choices) if x in sev_choices] or sev_choices
            default_roots = [x for x in preset_data.get("roots", []) if x in root_choices]

            f1, f2, f3, f4 = st.columns(4)
            sel_sevs = f1.multiselect("Severity", sev_choices, default=default_sevs, key=f"sa_sev_{chosen_preset}")
            sel_cats = f2.multiselect("Category", cat_choices, default=default_cats, key=f"sa_cat_{chosen_preset}")
            sel_scopes = f3.multiselect("Scope level", scope_choices, default=default_scopes, key=f"sa_scp_{chosen_preset}")
            sel_roots = f4.multiselect("Root group", root_choices, default=default_roots, key=f"sa_rt_{chosen_preset}")

            q1, q2, q3 = st.columns(3)
            q_path = q1.text_input("scope_path contains", value=str(preset_data.get("scope_path_query", "")), key=f"sa_qp_{chosen_preset}")
            q_loc = q2.text_input("location contains", value=str(preset_data.get("location_query", "")), key=f"sa_ql_{chosen_preset}")
            q_id = q3.text_input("identity contains", value=str(preset_data.get("identity_query", "")), key=f"sa_qi_{chosen_preset}")

            save_name = p_col2.text_input("Save current filters as preset", placeholder="e.g. Platform Team", key="sa_save_name")
            btn_c1, btn_c2 = p_col3.columns(2)
            btn_c1.write("")
            if btn_c1.button("💾 Save", key="sa_btn_save"):
                if save_name.strip():
                    presets[save_name.strip()] = {
                        "scopes": sel_scopes,
                        "categories": sel_cats,
                        "severity": sel_sevs,
                        "roots": sel_roots,
                        "scope_path_query": q_path,
                        "location_query": q_loc,
                        "identity_query": q_id,
                    }
                    sa.save_presets(presets)
                    st.success(f"Saved preset '{save_name.strip()}'.")
                    st.rerun()
            btn_c2.write("")
            if btn_c2.button("🗑 Delete", key="sa_btn_del", disabled=(chosen_preset == "(none)")):
                if chosen_preset in presets:
                    del presets[chosen_preset]
                    sa.save_presets(presets)
                    st.rerun()

        filtered = df.copy()
        if sel_sevs:
            filtered = filtered[filtered["severity"].isin(sel_sevs)]
        if sel_cats:
            filtered = filtered[filtered["category"].isin(sel_cats)]
        if sel_scopes:
            filtered = filtered[filtered["scope"].isin(sel_scopes)]
        if sel_roots:
            filtered = filtered[filtered["scope_path_root"].isin(sel_roots)]
        if q_path:
            filtered = filtered[filtered["scope_path"].str.contains(q_path, case=False, na=False)]
        if q_loc:
            filtered = filtered[filtered["location"].str.contains(q_loc, case=False, na=False)]
        if q_id:
            filtered = filtered[filtered["identity_display"].str.contains(q_id, case=False, na=False)]

        filtered = filtered.sort_values(["severity_rank", "scope_path", "identity_display"], ascending=[False, True, True])
        st.subheader(f"Matching findings ({len(filtered):,} of {len(df):,})")

        view_cols = ["severity", "category", "identity_type", "identity_display", "scope", "scope_path", "location", "web_url"]
        export_df = filtered[view_cols].rename(columns={"identity_display": "identity"})
        st.dataframe(
            export_df,
            hide_index=True,
            width="stretch",
            column_config={
                "severity": st.column_config.TextColumn("Severity"),
                "category": st.column_config.TextColumn("Category"),
                "identity_type": st.column_config.TextColumn("Type"),
                "identity": st.column_config.TextColumn("Identity", width="medium"),
                "scope": st.column_config.TextColumn("Scope"),
                "scope_path": st.column_config.TextColumn("Scope Path", width="medium"),
                "location": st.column_config.TextColumn("Location", width="medium"),
                "web_url": st.column_config.LinkColumn("GitLab", display_text="Open"),
            },
        )
        st.download_button(
            "⬇ Download filtered findings (CSV)",
            export_df.to_csv(index=False).encode("utf-8"),
            file_name=f"service_accounts_{ctx.month}_{'named' if ctx.named else 'team'}.csv",
            mime="text/csv",
        )

    with t_rot:
        st.subheader(f"Tokens expiring within 30 days ({len(s.expiring_tokens)})")
        if s.expiring_tokens.empty:
            st.success("No active access or deploy tokens expire within 30 days.")
        else:
            exp_view = s.expiring_tokens[["identity_type", "identity", "scope_path", "expires_at", "days_until_expiry", "severity", "web_url"]].copy()
            st.dataframe(
                exp_view,
                hide_index=True,
                width="stretch",
                column_config={
                    "days_until_expiry": st.column_config.NumberColumn("Days Left", format="%.0f d"),
                    "web_url": st.column_config.LinkColumn("Settings", display_text="Rotate Token"),
                },
            )

        c_ne, c_um = st.columns(2)
        with c_ne:
            ne_df = df[(df["identity_type"].isin({"project_access_token", "group_access_token", "bot_personal_access_token", "deploy_token"})) & df["active"] & (df["expires_at"] == "")]
            st.subheader(f"Non-expiring active tokens ({len(ne_df)})")
            st.dataframe(
                ne_df[["identity_type", "identity_display", "scope_path", "web_url"]].rename(columns={"identity_display": "identity"}),
                hide_index=True,
                width="stretch",
                column_config={"web_url": st.column_config.LinkColumn("Settings", display_text="Open")},
            )
        with c_um:
            um_df = df[(df["identity_type"] == "credential_ci_variable") & (df["masked"] == False)]  # noqa: E712
            st.subheader(f"Unmasked credential CI variables ({len(um_df)})")
            st.dataframe(
                um_df[["identity_display", "scope_path", "location", "web_url"]].rename(columns={"identity_display": "variable_key"}),
                hide_index=True,
                width="stretch",
                column_config={"web_url": st.column_config.LinkColumn("CI/CD Settings", display_text="Open")},
            )
