"""Shared setup for every page: import path, page config, sidebar (month + view)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from gitlab_web import jobs, metrics, snapshots  # noqa: E402

APP_TITLE = "GitLab Web Analysis & Reporting"
BRAND = "#2563eb"


def setup(page_title: str) -> tuple[str, bool]:
    """Configure the page and draw the sidebar. Returns (month, named_view)."""
    st.set_page_config(page_title=f"{page_title} · {APP_TITLE}", page_icon="📊", layout="wide")
    months = snapshots.list_snapshots()
    with st.sidebar:
        st.markdown(f"### {APP_TITLE}")
        if not months:
            st.warning("No snapshots yet. Run `python run_monthly.py import --help`.")
            st.stop()
        month = st.selectbox("Snapshot month", months[::-1], key="month")
        view = st.radio(
            "Audience", ["Named view (leadership)", "Team view (no names)"], key="view",
            help="Team view hides individuals everywhere in the app and in exports. Use it for anything the team will see.")
        named = view.startswith("Named")
        if named:
            st.caption("⚠️ Individuals are named on screen.")
        job = jobs.status()
        if job and job["state"] == "running":
            st.divider()
            st.caption(f"⏳ Collecting {job['month']}: {job['phase']}")
            st.progress(job["progress"])
            st.caption("Open **Snapshots** for details.")
    return month, named


def kpi_tile(col, k: "metrics.Kpi") -> None:
    delta = k.fmt_delta()
    # st.metric colours by the sign of the delta; "inverse" flips it for lower-is-better KPIs.
    color = "off" if not k.good else ("inverse" if k.good == "down" else "normal")
    col.metric(k.label, k.fmt(), delta, delta_color=color, help=k.definition)
