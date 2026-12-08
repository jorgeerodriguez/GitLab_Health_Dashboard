#!/usr/bin/env python3
"""Service Accounts Dashboard (now integrated into the Unified Portal, also runnable standalone).

Preferred unified launch:
    python launch_web_analysis.py          # http://localhost:5003/service-accounts

Standalone launch:
    streamlit run Service_Accounts_Dashboard.py
"""

from __future__ import annotations

import importlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_loaded_paths = sys.modules.get("gitlab_web.paths")
if _loaded_paths is not None and not hasattr(_loaded_paths, "SA_FINDINGS_CSV"):
    importlib.invalidate_caches()
    for _m in list(sys.modules):
        if _m == "common" or _m.startswith(("gitlab_web", "gitlab_pulse", "web_app")):
            sys.modules.pop(_m, None)

import streamlit as st  # noqa: E402

from web_app import common  # noqa: E402
from web_app.views import service_accounts  # noqa: E402


def main() -> None:
    st.set_page_config(
        page_title=f"Service Accounts · {common.APP_TITLE}",
        page_icon="🔑",
        layout="wide",
    )
    ctx = common.render_sidebar()
    st.info("💡 Service Accounts & Credentials is now part of the **Unified GitLab Health Portal** (`python launch_web_analysis.py`).")
    service_accounts.render(ctx)


if __name__ == "__main__":
    main()
