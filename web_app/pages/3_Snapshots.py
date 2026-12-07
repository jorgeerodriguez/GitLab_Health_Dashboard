import common  # noqa: F401
import pandas as pd
import streamlit as st

from gitlab_web import metrics, snapshots
from gitlab_web.paths import DATA_DIR, IDENTITIES_FILE

month, named = common.setup("Snapshots")
st.title("Snapshots & data health")

rows = []
for m in snapshots.list_snapshots():
    ds = snapshots.manifest(m)["datasets"]
    rows.append({"month": m, **{k: ds[k].get("as_of") or "yes" if k in ds else "–" for k in snapshots.DATASETS},
                 "note": snapshots.manifest(m).get("note", "")})
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
st.caption(f"Stored in {DATA_DIR}. Reports read only from here; nothing calls GitLab when a page loads.")

st.subheader("Add a month")
st.code("python run_monthly.py import --month 2026-12 \\\n"
        "  --sme sme_report.csv --sme-as-of 2026-12-15 \\\n"
        "  --iam-mrs reports/iam/iam_mrs_<date>.csv --iam-grants reports/iam/iam_grants_<date>.csv --iam-as-of <date>", language="bash")

st.subheader("Identity mapping")
if snapshots.has(month, "sme"):
    s = metrics.sme_summary(month)
    n = s.metrics["unmapped_identities"]
    if n:
        st.warning(f"{n} rows in {month} use usernames not listed in identities.toml. They are counted as separate people. "
                   "If one belongs to someone already listed, add it there.")
        if named:
            st.dataframe(s.lists["unmapped"], hide_index=True, width="stretch")
    else:
        st.success("Every username in the SME export is mapped, or is a known bot / outside account.")
st.caption(f"Edit {IDENTITIES_FILE} to add aliases, bots or outside accounts.")
