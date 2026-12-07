import common  # noqa: F401
import streamlit as st

from common import kpi_tile
from gitlab_web import metrics, snapshots
from gitlab_web.paths import IAM_DASHBOARD_HTML, IAM_PROPOSAL_HTML

month, named = common.setup("GCP IAM")
st.title(f"GCP IAM changes · {month}")
if not snapshots.has(month, "iam_mrs"):
    st.info(f"No IAM data in snapshot {month}.")
    st.stop()

rep = metrics.build(month)
s = metrics.iam_summary(month)
st.caption(f"IAM export as of {s.as_of}. Compared with: {rep.previous.get('iam_mrs') or 'no earlier snapshot'}.")
ks = [k for k in rep.kpis if k.area == "IAM"]
for col, k in zip(st.columns(len(ks)), ks):
    common.kpi_tile(col, k)

t1, t2, t3, t4 = st.tabs(["Trend & patterns", "Full IAM dashboard", "Self-service proposal", "Findings"])
with t1:
    st.markdown("**IAM merge requests created per month** (the latest month may be partial)")
    st.bar_chart(s.monthly.set_index("month")["mrs"], color=common.BRAND, height=300)
    g = s.grants[s.grants.action == "added"]
    st.markdown("**Most-added roles**")
    st.dataframe(g.role.value_counts().head(15).rename("grants added").reset_index(), hide_index=True, width="stretch")
    st.markdown("**By environment**")
    st.bar_chart(s.mrs.env.value_counts(), color=common.BRAND, height=240)

def embed(tab, path, note):
    with tab:
        if path.exists():
            st.caption(note)
            st.iframe(path, height=900)
        else:
            st.info(f"{path.name} not found in reports/iam/.")

embed(t2, IAM_DASHBOARD_HTML, "Interactive dashboard from GitLab_IAM_Report.py (latest run in reports/iam/).")
embed(t3, IAM_PROPOSAL_HTML, "Design document. Its headline figures were last refreshed on 2026-12-07; live evidence will move into this app next.")
with t4:
    for f in rep.findings:
        if f.area == "IAM":
            with st.container(border=True):
                st.markdown(f"**{f.title}**")
                st.write(f.text(named))
