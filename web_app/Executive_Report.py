"""Executive report: the one page to read (and export) each month."""

import common  # noqa: F401  (sets the import path)
import streamlit as st

from common import kpi_tile
from gitlab_web import metrics, report_html

month, named = common.setup("Executive Report")
rep = metrics.build(month)

st.title(f"Executive Report · {month}")
src = " · ".join(f"{k.replace('_mrs', '').upper()} as of {v or '?'}" for k, v in rep.sources.items())
st.caption(f"{src}   |   {'Named view' if named else 'Team view'}")

if not rep.kpis:
    st.info("This snapshot has no data yet.")
    st.stop()

for area, label in (("SME", "Contributors & ownership"), ("IAM", "GCP IAM changes")):
    ks = [k for k in rep.kpis if k.area == area]
    if not ks:
        if area == "SME":
            st.info(f"No contributor (SME) data in {month}. Run the SME export and import it with run_monthly.py.")
        continue
    st.subheader(label)
    cols = st.columns(len(ks))
    for c, k in zip(cols, ks):
        kpi_tile(c, k)

st.subheader("What changed")
changes = metrics.what_changed(rep)
if changes:
    for line in changes:
        st.markdown(f"- {line}")
else:
    st.caption("No earlier snapshot to compare with yet; changes appear once another month is added.")
used = {d: p for d, p in rep.previous.items() if p}
if used:
    st.caption("Compared with: " + ", ".join(f"{d.replace('_mrs', '').upper()} → {p}" for d, p in used.items()))

st.subheader("Findings")
icon = {"high": "🔴", "medium": "🟠", "info": "🔵"}
for f in rep.findings:
    with st.container(border=True):
        st.markdown(f"**{icon[f.severity]} {f.title}** · {f.area}")
        st.write(f.text(named))

st.subheader("Recommended actions")
for f in rep.findings:
    if f.severity != "info" and f.action(named):
        st.markdown(f"- {f.action(named)}")

st.divider()
st.markdown("**Export** (open the HTML and use the browser's *Print → Save as PDF* for a PDF)")
c1, c2 = st.columns(2)
c1.download_button("⬇ Team version (no names)", report_html.render(rep, False),
                   file_name=f"gitlab_executive_report_{month}_team.html", mime="text/html")
c2.download_button("⬇ Named version (leadership)", report_html.render(rep, True),
                   file_name=f"gitlab_executive_report_{month}_named.html", mime="text/html")

with st.expander("How to read these numbers"):
    st.markdown(
        "- Contributor totals are **minimums**: the export lists only the top 5 contributors per project.\n"
        "- Accounts of one person are merged (see `data/identities.toml`); bots and outside accounts are excluded from people rankings.\n"
        "- Changes use rolling activity windows, so read them as direction, not exact counts.\n"
        "- **Single-owner projects** merges a person's accounts. The 2026-11-15 PDF reported 24 because it did not merge one "
        "person's second email on six gitops projects; the same data gives 30 with full merging.\n"
        "- Hover a KPI's ⓘ for its definition.")
