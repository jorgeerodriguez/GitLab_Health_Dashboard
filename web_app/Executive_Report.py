"""Unified Streamlit entrypoint (`st.navigation`) for GitLab Health & Engineering Intelligence."""

from __future__ import annotations

import importlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Self-heal stale in-memory modules when hot-reloading an already-running Streamlit server
_EXPECTED_VERSION = "2.0.0"
_loaded_gw = sys.modules.get("gitlab_web")
_loaded_paths = sys.modules.get("gitlab_web.paths")
if (
    (_loaded_gw is not None and getattr(_loaded_gw, "__portal_version__", None) != _EXPECTED_VERSION)
    or (_loaded_paths is not None and not hasattr(_loaded_paths, "SA_FINDINGS_CSV"))
):
    importlib.invalidate_caches()
    for _mod_name in list(sys.modules):
        if _mod_name == "common" or _mod_name.startswith(("gitlab_web", "gitlab_pulse", "web_app")):
            sys.modules.pop(_mod_name, None)

import streamlit as st  # noqa: E402

import gitlab_web  # noqa: E402,F401
from web_app import common  # noqa: E402
from web_app.views import (  # noqa: E402
    cicd_pulse,
    contributors_skills,
    executive_summary,
    gcp_iam,
    knowledge_graph,
    service_accounts,
    snapshots_admin,
)

st.set_page_config(
    page_title=common.APP_TITLE,
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

ctx = common.render_sidebar()


def _page_exec() -> None:
    executive_summary.render(ctx)


def _page_cicd() -> None:
    cicd_pulse.render(ctx)


def _page_sme() -> None:
    contributors_skills.render(ctx)


def _page_iam() -> None:
    gcp_iam.render(ctx)


def _page_sa() -> None:
    service_accounts.render(ctx)


def _page_graph() -> None:
    knowledge_graph.render(ctx)


def _page_admin() -> None:
    snapshots_admin.render(ctx)


nav = st.navigation(
    {
        "Overview": [
            st.Page(_page_exec, title="Executive Summary", icon=":material/dashboard:", url_path="executive", default=True),
        ],
        "Engineering & Delivery": [
            st.Page(_page_cicd, title="CI/CD & Repo Hygiene", icon=":material/vital_signs:", url_path="cicd-pulse"),
            st.Page(_page_sme, title="Contributors & Skills", icon=":material/groups:", url_path="contributors"),
        ],
        "Security & Governance": [
            st.Page(_page_iam, title="GCP IAM Changes", icon=":material/shield_lock:", url_path="gcp-iam"),
            st.Page(_page_sa, title="Service Accounts & Keys", icon=":material/key:", url_path="service-accounts"),
        ],
        "Intelligence & Ops": [
            st.Page(_page_graph, title="Knowledge Graph", icon=":material/hub:", url_path="knowledge-graph"),
            st.Page(_page_admin, title="Snapshots & Admin", icon=":material/database:", url_path="snapshots"),
        ],
    }
)

nav.run()
