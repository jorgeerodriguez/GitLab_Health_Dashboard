import common  # noqa: F401
import pandas as pd
import streamlit as st

from gitlab_web import metrics, sme, snapshots
from gitlab_web.identities import load_identities
from gitlab_web.paths import IDENTITIES_FILE

month, named = common.setup("Contributors")
st.title(f"Contributors & ownership · {month}")
if not snapshots.has(month, "sme"):
    st.info(f"No SME data in snapshot {month}.")
    st.stop()

s = metrics.sme_summary(month)
m, L = s.metrics, s.lists
st.caption("Counts are minimums: only the top 5 contributors per project are listed. Bots and outside accounts excluded.")

c = st.columns(5)
c[0].metric("People", m["people"]); c[1].metric("Projects", m["projects"])
c[2].metric("MRs merged", f"{m['mrs_merged']:,.0f}"); c[3].metric("Approvals", f"{m['approvals']:,.0f}")
c[4].metric("Review comments", f"{m['review_comments']:,.0f}", help=f"Bots left a further {m['bot_comments']:,.0f}.")

if named:
    sc = s.scorecard
    st.subheader("Top 12 by SME score")
    top = sc.head(12).set_index("person")
    cc = st.columns(3)
    for col, field, title in zip(cc, ["mrs", "approvals", "review_comments"], ["MRs merged", "Approvals", "Review comments"]):
        col.markdown(f"**{title}**")
        col.bar_chart(top[field], horizontal=True, color=common.BRAND, height=360)
    st.subheader("Scorecard")
    q = st.text_input("Filter by name")
    view = sc[sc.person.str.contains(q, case=False)] if q else sc
    st.dataframe(view[["person", "mrs", "commits", "approvals", "review_comments", "projects", "rank1_projects",
                       "approvals_per_mr", "comments_per_approval", "commits_per_mr", "last_active_days"]].round(2),
                 hide_index=True, width="stretch")
    st.subheader("Topic leaders")
    try:
        from gitlab_web import graph
        if graph.ensure(month)[2]["stats"].get("deep_topic_share", 1) < 0.5:
            st.warning("This month's SME data was collected without per-file topics, so these topic leaders are not "
                       "comparable with months collected with `--deep` (e.g. 2026-11). Re-collect with deep topics to compare.")
    except Exception:
        pass
    st.dataframe(sme.topic_leaders(snapshots.read(month, "sme"), load_identities(IDENTITIES_FILE)),
                 hide_index=True, width="stretch")
else:
    st.subheader("Review depth")
    sc = s.scorecard
    d = pd.DataFrame({
        "Measure": ["Approvals", "Human review comments", "Comments per 100 approvals", "Share of comments from top 2 people",
                    "Frequent approvers who never commented", "Heavy shippers with <0.1 approvals per MR"],
        "Value": [f"{m['approvals']:,.0f}", f"{m['review_comments']:,.0f}", f"{m['comments_per_100_approvals']:.0f}",
                  f"{m['top2_comment_share']:.0f}%", str(m["no_comment_approvers"]), str(m["heavy_shippers"])]})
    st.dataframe(d, hide_index=True, width="stretch")
    st.markdown("**Approvals per person**, anonymised (shows how concentrated reviewing is)")
    dist = sc.sort_values("approvals", ascending=False).reset_index(drop=True)
    dist.index = [f"#{i + 1}" for i in dist.index]
    st.bar_chart(dist["approvals"].head(20), color=common.BRAND, height=280)

st.subheader(f"Single-owner projects ({m['single_owner_projects']})")
so = L["single_owner"].copy()
cols = ["short", "owner_share", "last_active_days"] + (["owner"] if named else [])
so = so[cols].rename(columns={"short": "project", "owner_share": "share_%", "owner": "owner"})
st.dataframe(so.round(1), hide_index=True, width="stretch")

a, b = st.columns(2)
a.subheader(f"Merging without approval ({m['no_approval_projects']})")
a.dataframe(L["no_approval"][["short", "mrs", "last_active_days"]].rename(columns={"short": "project"}),
            hide_index=True, width="stretch")
b.subheader(f"Stale projects, >{sme.STALE_DAYS} days ({m['stale_projects']})")
b.dataframe(L["stale"].sort_values("last_active_days", ascending=False)[["short", "last_active_days"]]
            .rename(columns={"short": "project"}), hide_index=True, width="stretch")
