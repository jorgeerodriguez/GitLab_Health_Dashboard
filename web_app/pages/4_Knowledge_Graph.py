import common  # noqa: F401
import pandas as pd
import streamlit as st

from gitlab_web import graph, graph_queries as q, snapshots

month, named = common.setup("Knowledge Graph")
st.title(f"Knowledge graph · {month}")

if not (snapshots.has(month, "iam_mrs") or (snapshots.snapshot_dir(month) / "sme_cache.json").exists()):
    st.info(f"Snapshot {month} has no SME cache or IAM data to build a graph from.")
    st.stop()


@st.cache_data(show_spinner="Building graph…")
def load(month: str, version: float):
    return graph.ensure(month)


nodes, edges, meta = load(month, graph._stamp(month)["snapshot_version"] + graph._stamp(month)["cache_mtime"]
                          + graph._stamp(month)["identities_mtime"])
stats = meta["stats"]
st.caption(f"{meta['nodes']:,} nodes · {meta['edges']:,} edges · built {meta['built_at'][:16].replace('T', ' ')} from this snapshot, "
           "locally. People are connected across the SME and IAM worlds by their GitLab identity. "
           + ("" if named else "**Team view:** individuals are hidden."))

tabs = st.tabs(["Overview", "If someone leaves", "Review network", "Ticket chains", "Access reach (IAM)", "Explore", "Changes"])

# ---------------------------------------------------------------- Overview
with tabs[0]:
    s = q.summary(nodes, edges)
    a, b = st.columns(2)
    a.markdown("**Nodes**"); a.dataframe(pd.Series(s["nodes"], name="count").rename_axis("type").reset_index(), hide_index=True, width="stretch")
    b.markdown("**Relationships**"); b.dataframe(pd.Series(s["edges"], name="count").rename_axis("type").reset_index(), hide_index=True, width="stretch")
    st.markdown("**Data quality** (what limits the answers)")
    notes = []
    if "sme_people" in stats:
        notes.append(f"The SME cache covers **{stats['sme_people']} people**, not just the top 5 per project, so the graph sees everyone.")
        if stats.get("unmapped_people"):
            notes.append(f"{stats['unmapped_people']} people are not in `identities.toml` and count as separate people; "
                         "some may be aliases of someone already listed. Their numbers are real, but a person's activity may be split.")
        if stats.get("deep_topic_share", 1) < 0.5:
            notes.append(f"⚠️ This month's SME data was collected **without** per-file topics ({stats['deep_topic_share']:.0%} of signals "
                         "have them). Topic nodes and topic leaders are not comparable with deep months.")
    if "iam_grants" in stats:
        notes.append(f"{stats['iam_grants_unresolved']:,} of {stats['iam_grants']:,} IAM grant changes ({stats['iam_grants_unresolved'] / stats['iam_grants']:.0%}) "
                     "could not name both a member and a role from the diff, so they have no edge. Access answers are a lower bound.")
    for n_ in notes:
        st.markdown(f"- {n_}")

# ---------------------------------------------------------------- Leave impact
with tabs[1]:
    thr = st.slider("Counts as 'depends on one person' at", 0.5, 0.95, 0.7, 0.05, key="thr")
    dep = q.dependency_summary(nodes, edges, thr)
    st.markdown(f"**{int(dep.projects.sum())} projects and {int(dep.iam_repos.sum())} IAM repos** are dominated by a single person "
                f"(at ≥{thr:.0%}, with at least 3 MRs), spread over **{len(dep)} people**.")
    if named:
        st.dataframe(dep, hide_index=True, width="stretch")
        people = nodes[nodes.type == "person"].sort_values("label")
        pick = st.selectbox("If this person left…", people.node_id, format_func=lambda i: people.set_index("node_id").label[i])
        for title, df in q.leave_impact(nodes, edges, pick, thr).items():
            st.markdown(f"**{title}** ({len(df)})")
            if len(df):
                show = df.copy()
                for c in ("share", "next_share"):
                    if c in show:
                        show[c] = (show[c] * 100).round(0).astype(int).astype(str) + "%"
                st.dataframe(show, hide_index=True, width="stretch")
    else:
        st.dataframe(pd.DataFrame({"people holding ≥1 dominated project": [int((dep.projects > 0).sum())],
                                   "most projects held by one person": [int(dep.projects.max()) if len(dep) else 0]}),
                     hide_index=True, width="stretch")
        st.caption("Per-person answers are in the Named view.")

# ---------------------------------------------------------------- Review network
with tabs[2]:
    c1, c2 = st.columns(2)
    min_ap = c1.slider("Minimum approvals in a pair", 5, 100, 20, key="min_ap")
    shr = c2.slider("Share of the author's approvals", 0.2, 0.9, 0.4, 0.05, key="shr")
    rc = q.review_concentration(nodes, edges, min_ap, shr)
    st.markdown(f"**{len(rc['pairs'])} reviewer→author pairs** where one reviewer gives ≥{shr:.0%} of an author's approvals "
                f"({rc['n_reviewers']} human reviewers, {rc['n_authors']} authors with 10+ merged MRs).")
    low = rc["coverage"][(rc["coverage"].merged_mrs >= 10) & (rc["coverage"].approvals_per_merged_mr < 0.6)]
    st.markdown(f"**{len(low)} authors** get fewer than 0.6 approvals per merged MR (many of their MRs merge without a human approval).")
    if named:
        st.dataframe(rc["pairs"], hide_index=True, width="stretch")
        st.markdown("**Review coverage: approvals received per merged MR (lowest first, 10+ MRs)**")
        st.dataframe(rc["coverage"][rc["coverage"].merged_mrs >= 10].head(15), hide_index=True, width="stretch")
    else:
        st.caption("Names are hidden in Team view; the counts above are the pattern.")

# ---------------------------------------------------------------- Ticket chains
with tabs[3]:
    tc = q.ticket_chains(nodes, edges, st.slider("Minimum repos per ticket", 2, 6, 2, key="minrepos"))
    st.markdown(f"**{len(tc)} Jira tickets** needed merge requests in several repos. The longest chains are the clearest "
                "candidates for one declarative request instead of many MRs.")
    cols = ["ticket", "mrs", "repos", "authors", "days", "example"] + (["author_names"] if named else [])
    st.dataframe(tc[cols].head(50), hide_index=True, width="stretch")

# ---------------------------------------------------------------- Access reach
with tabs[4]:
    if "iam_grants" not in stats:
        st.info("No IAM data in this snapshot.")
    else:
        types = ("user", "group", "service_account") if named else ("group", "service_account")
        rr = q.risky_reach(nodes, edges, types, st.slider("Minimum repos reached", 2, 8, 2, key="minreach"))
        st.markdown(f"**{len(rr)} members** were granted high-risk roles (admin, impersonation, owner/editor) in several repos. "
                    "These are changes seen in MR diffs, not current permissions.")
        if not named:
            st.caption("Individual `user:` bindings are hidden in Team view.")
        if rr.unresolved_reference.any():
            st.caption("Members written as `${…}` are Terraform references the diff could not resolve to an email.")
        st.dataframe(rr.drop(columns=["unresolved_reference"]).head(60), hide_index=True, width="stretch")

# ---------------------------------------------------------------- Explore
with tabs[5]:
    allowed = ["person", "project", "ticket", "member", "role", "topic"] if named else ["project", "ticket", "role", "topic", "member"]
    c1, c2 = st.columns([1, 2])
    kind = c1.selectbox("Type", allowed)
    text = c2.text_input("Search", placeholder="e.g. a project, ticket key or role")
    hits = q.search(nodes, text, [kind]) if text else nodes[nodes.type == kind].head(30)[["node_id", "type", "label"]]
    if not named and kind == "member":
        hits = hits[~hits.node_id.str.startswith("member:user:")]
    if hits.empty:
        st.caption("No match.")
    else:
        sel = st.selectbox("Pick one", hits.node_id, format_func=lambda i: hits.set_index("node_id").label[i])
        dot, tab = q.neighbourhood_dot(nodes, edges, sel, hide_people=not named)
        st.graphviz_chart(dot, width="stretch")
        st.dataframe(tab, hide_index=True, width="stretch")
    st.markdown("**How are two things connected?**")
    if named:
        x, y = st.columns(2)
        a_t, b_t = x.text_input("From", key="cf_a"), y.text_input("To", key="cf_b")
        if a_t and b_t:
            ha, hb = q.search(nodes, a_t, limit=5), q.search(nodes, b_t, limit=5)
            if ha.empty or hb.empty:
                st.caption("Nothing matches one of the two.")
            else:
                path = q.connection(nodes, edges, ha.node_id.iloc[0], hb.node_id.iloc[0])
                st.caption(f"Using the first matches: {ha.label.iloc[0]} → {hb.label.iloc[0]}")
                if path:
                    for u, how, v in path:
                        st.markdown(f"- **{u}** —{how}→ **{v}**")
                else:
                    st.caption("No connection within 6 steps (bots and topics are ignored).")
    else:
        st.caption("Paths run through people, so the connection finder is Named view only.")

# ---------------------------------------------------------------- Changes
with tabs[6]:
    months = [m for m in snapshots.list_snapshots() if m != month and m < month]
    if not months:
        st.info("No earlier snapshot to compare with.")
    else:
        prev = st.selectbox("Compare with", months[::-1])
        a = load(prev, graph._stamp(prev)["snapshot_version"] + graph._stamp(prev)["cache_mtime"] + graph._stamp(prev)["identities_mtime"])
        cmp_ = q.compare((a[0], a[1]), (nodes, edges))
        st.dataframe(cmp_.rename(columns={"before": prev, "after": month}), hide_index=True, width="stretch")
        st.caption("Counts depend on collection settings: if one month was collected without per-file topics, topic nodes and "
                   "HAS_TOPIC edges differ for that reason, not because the work changed.")
