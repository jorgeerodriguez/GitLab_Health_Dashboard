"""Shared setup, sidebar controls, URL query-param state, and KPI card helpers for the unified portal."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from gitlab_web import jobs, metrics, snapshots  # noqa: E402
from web_app import charts  # noqa: E402

APP_TITLE = "GitLab Health & Engineering Intelligence"
BRAND = "#2563eb"
_EMAIL_REDACT_RE = re.compile(r"(user:)?([a-zA-Z0-9._%+-]+)@(audacy\.com|[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})")


@dataclass
class PortalContext:
    month: str
    named: bool
    subgroup: str | None
    sme_mode: str


def redact_html_emails(html_text: str) -> str:
    """Mask individual corporate/personal email addresses inside embedded HTML documents in Team view."""
    def _repl(m: re.Match) -> str:
        prefix = m.group(1) or ""
        local = m.group(2)
        domain = m.group(3)
        if "gserviceaccount.com" in domain.lower():
            return m.group(0)
        return f"{prefix}{local[:1]}***@{domain}"
    return _EMAIL_REDACT_RE.sub(_repl, html_text)


def render_sidebar() -> PortalContext:
    """Draw the unified global sidebar controls and sync with URL query parameters."""
    months = snapshots.list_snapshots()
    qp = st.query_params

    with st.sidebar:
        st.markdown(f"### {APP_TITLE}")
        st.caption("Unified CI/CD, Ownership, IAM & Non-Human Identity Portal")

        if not months:
            st.warning("No snapshots yet. Run `python run_monthly.py collect --month YYYY-MM`.")
            st.stop()

        rev_months = months[::-1]
        qp_month = qp.get("month", "")
        default_m_idx = rev_months.index(qp_month) if qp_month in rev_months else 0
        month = st.selectbox("Snapshot month", rev_months, index=default_m_idx, key="portal_month")

        qp_view = qp.get("view", "team").lower()
        view_options = ["Team view (no names)", "Named view (leadership)"]
        default_v_idx = 1 if qp_view == "named" else 0
        view = st.radio(
            "Audience mode",
            view_options,
            index=default_v_idx,
            key="portal_view",
            help="Team view strips individual names, usernames, and personal emails across every page and export.",
        )
        named = view.startswith("Named")
        if named:
            st.warning("⚠️ Named view active — individuals are shown on screen.")
        else:
            st.success("🔒 Team view active — individual identities hidden.")

        subgroups = metrics.available_subgroups(month)
        sub_options = ["(All groups)"] + subgroups
        qp_sub = qp.get("subgroup", "")
        default_s_idx = sub_options.index(qp_sub) if qp_sub in sub_options else 0
        chosen_sub = st.selectbox(
            "Subgroup filter",
            sub_options,
            index=default_s_idx,
            key="portal_subgroup",
            help="Scope contributors, CI/CD pipelines, and service accounts to a specific subgroup.",
        )
        subgroup = None if chosen_sub == "(All groups)" else chosen_sub

        with st.expander("Advanced settings"):
            mode_label = st.radio(
                "SME dataset mode",
                ["Full cache (all contributors)", "Top-5 CSV (legacy baseline)"],
                index=0,
                key="portal_sme_mode",
                help="Full cache resolves aliases before scoring and includes every contributor; Top-5 CSV matches the original November 2026 PDF floor.",
            )
            sme_mode = "cache" if mode_label.startswith("Full") else "csv"

        # Sync URL query params for bookmarking / sharing
        qp["month"] = month
        qp["view"] = "named" if named else "team"
        if subgroup:
            qp["subgroup"] = subgroup
        elif "subgroup" in qp:
            del qp["subgroup"]

        job = jobs.status()
        if job and job["state"] == "running":
            st.divider()
            st.caption(f"⏳ Collecting **{job['month']}** · {job['phase']}")
            st.progress(job["progress"])
            st.caption("Open **Snapshots & Admin** for live logs.")

    return PortalContext(month=month, named=named, subgroup=subgroup, sme_mode=sme_mode)


def setup(page_title: str) -> tuple[str, bool]:
    """Legacy helper retained for standalone compatibility: returns (month, named)."""
    st.set_page_config(page_title=f"{page_title} · {APP_TITLE}", page_icon="📊", layout="wide")
    ctx = render_sidebar()
    return ctx.month, ctx.named


def kpi_card(col, k: metrics.Kpi, show_sparkline: bool = True) -> None:
    """Render an executive KPI card with semantic delta badge and optional inline Plotly sparkline."""
    delta = k.fmt_delta()
    color = "off" if not k.good else ("inverse" if k.good == "down" else "normal")
    badge = "Flow" if k.kind == "flow" else "Posture"
    with col:
        with st.container(border=True):
            st.metric(
                label=k.label,
                value=k.fmt(),
                delta=f"{delta} vs {k.previous_month}" if delta and k.previous_month else delta,
                delta_color=color,
                help=f"[{badge} KPI] {k.definition}",
            )
            if show_sparkline and len(k.history) >= 2:
                fig = charts.sparkline_figure(k.history, k.good, k.trend)
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=f"spark_{k.area}_{k.key}")


def kpi_tile(col, k: metrics.Kpi) -> None:
    kpi_card(col, k, show_sparkline=False)
