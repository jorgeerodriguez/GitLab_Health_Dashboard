"""Snapshots, Multi-Domain Collection & In-App Identity Mapping Editor."""

from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st

from gitlab_web import identities, jobs, metrics, snapshots
from gitlab_web.paths import DATA_DIR, IDENTITIES_FILE
from web_app import common


def _fmt_sec(sec: float | None) -> str:
    if sec is None:
        return "–"
    s = int(max(sec, 0))
    return f"{s // 3600}h {s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m {s % 60:02d}s"


def _render_job(job: dict) -> None:
    label = {
        "running": "⏳ Running",
        "done": "✅ Finished",
        "failed": "❌ Failed",
        "cancelled": "⏹ Cancelled",
    }[job["state"]]
    st.markdown(f"**{label}** · Snapshot `{job['month']}` · Phase: **{job['phase']}**")
    st.progress(job["progress"])
    c = st.columns(4)
    c[0].metric("SME Projects Read", f"{job['projects_done']}" + (f" / ~{job['projects_total']}" if job["projects_total"] else ""))
    c[1].metric("Project Errors", job["errors"])
    c[2].metric("Elapsed", _fmt_sec(job["elapsed"]))
    c[3].metric("Estimated Remaining", _fmt_sec(job["eta"]) if job["state"] == "running" else "–")
    with st.expander("Live collector log tail"):
        st.code("\n".join(job["tail"]) or "(waiting for output…)", language="text")


def _poll_job() -> None:
    job = jobs.status()
    if job is None:
        return
    _render_job(job)
    if job["state"] == "running":
        c1, _ = st.columns([1, 4])
        if c1.button("⏹ Cancel collection", key="admin_cancel_job"):
            jobs.cancel()
            st.rerun()
        st.session_state["job_was_running"] = True
    elif st.session_state.pop("job_was_running", False):
        st.cache_data.clear()
        st.rerun()


def render(ctx: common.PortalContext) -> None:
    st.title("Snapshots, Collection & Identity Governance")

    # 1. Snapshot Inventory Matrix
    st.subheader("Local snapshot inventory")
    key_datasets = ["sme_cache", "sme", "iam_mrs", "iam_grants", "pulse_pipelines", "sa_findings"]
    rows = []
    for m in snapshots.list_snapshots():
        man = snapshots.manifest(m)
        ds = man.get("datasets", {})
        row: dict[str, object] = {"month": m}
        for k in key_datasets:
            if k in ds:
                row[k] = ds[k].get("as_of") or "✓"
            elif snapshots.has(m, k):
                row[k] = "✓ (on disk)"
            else:
                row[k] = "–"
        row["note"] = man.get("note", "")
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"Snapshots live in `{DATA_DIR}`. Every page works 100% offline from these local files.")

    # 2. Unified Background Collection Launcher
    st.subheader("Run data collection")
    st.caption(
        "Runs read-only GitLab GraphQL/REST collectors in a detached background process using `.env` credentials. "
        "Incremental mode reuses prior `sme_cache.json` and `iam_diff_cache.json` watermarks to finish in minutes."
    )
    running = jobs.is_running()
    scope_map = {
        "Standard Monthly (SME + GCP IAM)": ["sme", "iam"],
        "Full Platform (SME + IAM + CI/CD Pulse + Service Accounts)": ["sme", "iam", "pulse", "sa"],
        "SME Contributors only": ["sme"],
        "GCP IAM only": ["iam"],
        "CI/CD Pulse only": ["pulse"],
        "Service Accounts & Credentials only": ["sa"],
    }
    with st.form("unified_collect_form", border=True):
        a, b = st.columns([1, 2])
        target = a.text_input("Target snapshot month (YYYY-MM)", value=date.today().strftime("%Y-%m"), disabled=running)
        scope_lbl = b.selectbox("Collectors to run", list(scope_map.keys()), disabled=running)
        chosen_collectors = scope_map[scope_lbl]

        o1, o2, o3 = st.columns(3)
        deep = o1.checkbox("Deep file-path topics (SME)", value=True, disabled=running or "sme" not in chosen_collectors)
        incremental = o2.checkbox("Incremental delta mode (recommended)", value=True, disabled=running)
        confirm = o3.checkbox("Confirm & launch background job", disabled=running)

        go = st.form_submit_button("▶ Start background collection", disabled=running, type="primary")

    if go:
        if not confirm:
            st.error("Tick 'Confirm & launch background job' first.")
        else:
            try:
                only_arg = chosen_collectors[0] if len(chosen_collectors) == 1 and chosen_collectors[0] in ("sme", "iam") else None
                cols_arg = None if only_arg or chosen_collectors == ["sme", "iam"] else chosen_collectors
                jobs.start(target, only=only_arg, deep=deep, collectors=cols_arg, full_refresh=not incremental)
                st.rerun()
            except (RuntimeError, ValueError) as exc:
                st.error(str(exc))

    poll_frag = st.fragment(run_every="4s" if running else None)(_poll_job)
    poll_frag()

    st.divider()

    # 3. Interactive Identity Mapping Editor
    st.subheader("Identity resolution & alias curation (`identities.toml`)")
    if not snapshots.has_sme(ctx.month):
        st.info(f"No SME data in `{ctx.month}` to check identities against.")
        return

    s = metrics.sme_summary(ctx.month, mode="cache")
    unmapped_raw = s.lists["unmapped"]
    ident = identities.load_identities(IDENTITIES_FILE)
    suggestions = identities.suggest_identity_matches(unmapped_raw, ident)

    if suggestions.empty:
        st.success(f"Every username/email in `{ctx.month}` is mapped in `identities.toml` (or classified as bot / outside).")
        return

    st.warning(
        f"**{len(suggestions)} unmapped usernames/emails** ({int(suggestions['signals'].sum()):,} contribution signals) in `{ctx.month}` "
        "are not yet listed in `data/identities.toml` and are currently counted as separate individuals."
    )

    if not ctx.named:
        st.info(
            "🔒 Unmapped usernames and emails are hidden in **Team view**. "
            "Switch **Audience mode** in the sidebar to **Named view (leadership)** to use the interactive Identity Mapper."
        )
        return

    canonical_people = ident.canonical_names()
    action_choices = ["(skip)", "Map to existing person", "Create new person", "Mark as Bot", "Mark as Outside"]

    edit_df = suggestions.copy()
    default_actions = []
    default_targets = []
    for r in edit_df.itertuples(index=False):
        if r.suggested_person == "[Bot]":
            default_actions.append("Mark as Bot")
            default_targets.append("")
        elif r.suggested_person and r.confidence >= 0.72:
            default_actions.append("Map to existing person")
            default_targets.append(r.suggested_person)
        else:
            default_actions.append("(skip)")
            default_targets.append(r.suggested_person or r.display_name or "")

    edit_df["action"] = default_actions
    edit_df["target_person"] = default_targets

    st.caption(
        "High-confidence fuzzy matches (`≥0.72`) and obvious bots are pre-selected below. "
        "Adjust `Action` / `Target Person` and click **Apply selected mappings** to update `data/identities.toml` (auto-backed up to `.toml.bak`)."
    )
    edited = st.data_editor(
        edit_df[["username", "display_name", "signals", "projects", "suggested_person", "confidence", "action", "target_person"]],
        hide_index=True,
        width="stretch",
        disabled=["username", "display_name", "signals", "projects", "suggested_person", "confidence"],
        column_config={
            "username": st.column_config.TextColumn("GitLab Username / Email"),
            "display_name": st.column_config.TextColumn("Display Name"),
            "signals": st.column_config.NumberColumn("Signals"),
            "projects": st.column_config.NumberColumn("Repos"),
            "suggested_person": st.column_config.TextColumn("Fuzzy Suggestion"),
            "confidence": st.column_config.NumberColumn("Match Score", format="%.2f"),
            "action": st.column_config.SelectboxColumn("Action", options=action_choices, required=True),
            "target_person": st.column_config.TextColumn(
                "Canonical Person Name",
                help=f"Existing people ({len(canonical_people)}): {', '.join(canonical_people[:8])}…",
            ),
        },
        key=f"ident_editor_{ctx.month}",
    )

    if st.button("💾 Apply selected mappings to identities.toml", type="primary"):
        action_code = {
            "Map to existing person": "person",
            "Create new person": "new_person",
            "Mark as Bot": "bot",
            "Mark as Outside": "outside",
        }
        batch = []
        for r in edited.itertuples(index=False):
            code = action_code.get(r.action)
            if not code:
                continue
            batch.append({"username": r.username, "action": code, "target": r.target_person})
        applied = identities.apply_identity_updates(IDENTITIES_FILE, batch)
        if applied:
            metrics._sme_summary_cached.cache_clear()
            metrics._iam_summary_cached.cache_clear()
            metrics._pulse_summary_cached.cache_clear()
            st.cache_data.clear()
            st.success(f"Updated {applied} identity mapping(s) in `{IDENTITIES_FILE.name}` and refreshed caches.")
            st.rerun()
        else:
            st.info("No rows had an active mapping action selected.")
