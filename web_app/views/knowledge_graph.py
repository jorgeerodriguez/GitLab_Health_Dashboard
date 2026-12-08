"""Knowledge Graph: interactive Plotly network, peer-review heatmap, leave-impact analysis, and ticket chains."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from gitlab_web import graph, graph_queries as q, sa, snapshots
from web_app import charts, common


@st.cache_data(show_spinner="Loading knowledge graph…")
def _load_graph(month: str, key: tuple):
    return graph.ensure(month)


def render(ctx: common.PortalContext) -> None:
    st.title(f"Knowledge Graph · {ctx.month}")

    if not (snapshots.has(ctx.month, "iam_mrs") or (snapshots.snapshot_dir(ctx.month) / "sme_cache.json").exists()):
        st.info(f"Snapshot {ctx.month} has no SME cache or IAM data to build a graph from.")
        return

    nodes, edges, meta = _load_graph(ctx.month, graph.cache_key(ctx.month))
    stats = meta["stats"]
    st.caption(
        f"**{meta['nodes']:,}** nodes · **{meta['edges']:,}** edges · built `{meta['built_at'][:16].replace('T', ' ')}` locally · "
        + ("Named view" if ctx.named else "🔒 Team view (individuals anonymized)")
    )

    tabs = st.tabs([
        "Interactive Explorer",
        "Review Network & Matrix",
        "If Someone Leaves",
        "Cross-Repo Ticket Chains",
        "IAM Access Reach",
        "Snapshot Graph Diff",
    ])

    # ---------------------------------------------------------------- Interactive Explorer
    with tabs[0]:
        allowed = ["project", "topic", "ticket", "role", "member"]
        if ctx.named:
            allowed.insert(0, "person")

        f1, f2, f3, f4 = st.columns([1.2, 2.2, 1, 1])
        kind = f1.selectbox("Node type", allowed, key="kg_kind")
        text = f2.text_input("Search label or ID", placeholder="e.g. terraform, gke, JIRA-123, roles/owner", key="kg_search")
        hops = f3.slider("Hops", 1, 2, 1, key="kg_hops")
        max_n = f4.slider("Max nodes", 20, 90, 45, 5, key="kg_maxn")

        hits = q.search(nodes, text, [kind]) if text else nodes[nodes.type == kind].head(40)[["node_id", "type", "label"]]
        if not ctx.named and kind == "member":
            hits = hits[~hits.node_id.str.startswith("member:user:")]

        if hits.empty:
            st.caption("No matching nodes.")
        else:
            lbl_lookup = hits.set_index("node_id")["label"].to_dict()
            sel = st.selectbox("Center node", hits.node_id, format_func=lambda i: lbl_lookup.get(i, i), key="kg_sel")
            n_df, e_df = q.interactive_subgraph(nodes, edges, center=sel, hops=hops, max_nodes=max_n, hide_people=not ctx.named)
            with st.container(border=True):
                st.plotly_chart(
                    charts.network_plotly_chart(n_df, e_df, title=f"Neighborhood around {lbl_lookup.get(sel, sel)}"),
                    width="stretch",
                )
            _, neigh_tab = q.neighbourhood_dot(nodes, edges, sel, limit=35, hide_people=not ctx.named)
            st.dataframe(neigh_tab, hide_index=True, width="stretch")

        st.divider()
        st.subheader("Shortest relationship path between two entities")
        if ctx.named:
            p1, p2 = st.columns(2)
            a_t = p1.text_input("From entity", key="kg_path_a", placeholder="Person, project, role, or ticket")
            b_t = p2.text_input("To entity", key="kg_path_b", placeholder="Person, project, role, or ticket")
            if a_t and b_t:
                ha, hb = q.search(nodes, a_t, limit=5), q.search(nodes, b_t, limit=5)
                if ha.empty or hb.empty:
                    st.caption("No match for one of the inputs.")
                else:
                    path = q.connection(nodes, edges, ha.node_id.iloc[0], hb.node_id.iloc[0])
                    st.caption(f"Shortest path: **{ha.label.iloc[0]}** → **{hb.label.iloc[0]}**")
                    if path:
                        for u, how, v in path:
                            st.markdown(f"- **{u}** —`{how}`→ **{v}**")
                    else:
                        st.caption("No path within 6 hops (bots and topics excluded).")
        else:
            st.caption("🔒 Shortest-path search traverses individual people and is available in **Named view**.")

    # ---------------------------------------------------------------- Review Network & Matrix
    with tabs[1]:
        mat = q.review_matrix(nodes, edges, top_n=14, named=ctx.named)
        with st.container(border=True):
            st.plotly_chart(charts.review_heatmap_chart(mat), width="stretch")

        c1, c2 = st.columns(2)
        min_ap = c1.slider("Minimum approvals in a reviewer→author pair", 5, 100, 20, key="kg_min_ap")
        shr = c2.slider("Share of the author's approvals", 0.2, 0.9, 0.4, 0.05, key="kg_shr")
        rc = q.review_concentration(nodes, edges, min_ap, shr)
        low = rc["coverage"][(rc["coverage"].merged_mrs >= 10) & (rc["coverage"].approvals_per_merged_mr < 0.6)]
        st.markdown(
            f"- **{len(rc['pairs'])} reviewer→author pairs** where one reviewer gives ≥{shr:.0%} of an author's approvals "
            f"({rc['n_reviewers']} human reviewers, {rc['n_authors']} authors with 10+ merged MRs).\n"
            f"- **{len(low)} authors** average fewer than `0.6` human approvals per merged MR."
        )
        if ctx.named:
            p_left, p_right = st.columns(2)
            with p_left:
                st.markdown("**Concentrated reviewer→author pairs**")
                st.dataframe(rc["pairs"], hide_index=True, width="stretch")
            with p_right:
                st.markdown("**Lowest review coverage (authors with 10+ MRs)**")
                st.dataframe(rc["coverage"][rc["coverage"].merged_mrs >= 10].head(20), hide_index=True, width="stretch")

    # ---------------------------------------------------------------- If Someone Leaves
    with tabs[2]:
        thr = st.slider("Dominance threshold (share of MRs / approvals)", 0.5, 0.95, 0.7, 0.05, key="kg_thr")
        dep = q.dependency_summary(nodes, edges, thr)
        st.markdown(
            f"**{int(dep.projects.sum())} SME projects** and **{int(dep.iam_repos.sum())} IAM repos** are dominated by a single person "
            f"(at ≥{thr:.0%}, ≥3 MRs), spread across **{len(dep)} people**."
        )
        if ctx.named:
            st.dataframe(dep, hide_index=True, width="stretch")
            people = nodes[nodes.type == "person"].sort_values("label")
            p_labels = people.set_index("node_id")["label"].to_dict()
            pick = st.selectbox("Simulate departure / rotation for", people.node_id, format_func=lambda i: p_labels.get(i, i), key="kg_leave_pick")
            for title, df in q.leave_impact(nodes, edges, pick, thr).items():
                st.markdown(f"**{title}** ({len(df)})")
                if len(df):
                    show = df.copy()
                    for col_s in ("share", "next_share"):
                        if col_s in show:
                            show[col_s] = (show[col_s] * 100).round(0).astype(int).astype(str) + "%"
                    st.dataframe(show, hide_index=True, width="stretch")
        else:
            anon_dep = dep.drop(columns=["person"]).copy()
            anon_dep.insert(0, "holder_rank", [f"Contributor #{i + 1}" for i in range(len(anon_dep))])
            st.dataframe(anon_dep.head(20), hide_index=True, width="stretch")
            st.caption("🔒 Individual names and succession candidates are shown in **Named view**.")

    # ---------------------------------------------------------------- Cross-Repo Ticket Chains
    with tabs[3]:
        min_repos = st.slider("Minimum repositories touched by one Jira ticket", 2, 6, 2, key="kg_minrepos")
        tc = q.ticket_chains(nodes, edges, min_repos)
        st.markdown(
            f"**{len(tc)} Jira tickets** required coordinated merge requests across ≥{min_repos} repositories — "
            "prime candidates for declarative multi-environment self-service."
        )
        cols = ["ticket", "mrs", "repos", "authors", "days", "example"] + (["author_names"] if ctx.named else [])
        st.dataframe(tc[cols].head(60), hide_index=True, width="stretch")

    # ---------------------------------------------------------------- IAM Access Reach
    with tabs[4]:
        if "iam_grants" not in stats:
            st.info("No IAM data in this snapshot.")
        else:
            types = ("user", "group", "service_account") if ctx.named else ("group", "service_account")
            min_reach = st.slider("Minimum repositories reached with high-risk roles", 2, 8, 2, key="kg_minreach")
            rr = q.risky_reach(nodes, edges, types, min_reach)
            if not ctx.named and not rr.empty:
                rr = rr.copy()
                rr["member"] = [sa.mask_identity_for_team(m_val, mt) for m_val, mt in zip(rr["member"], rr["member_type"])]
            st.markdown(f"**{len(rr)} principals** received high-risk roles across ≥{min_reach} repositories.")
            st.dataframe(rr.drop(columns=["unresolved_reference"], errors="ignore").head(60), hide_index=True, width="stretch")

    # ---------------------------------------------------------------- Snapshot Graph Diff
    with tabs[5]:
        s_counts = q.summary(nodes, edges)
        c_n, c_e = st.columns(2)
        c_n.markdown("**Current Snapshot Nodes**")
        c_n.dataframe(pd.Series(s_counts["nodes"], name="count").rename_axis("type").reset_index(), hide_index=True, width="stretch")
        c_e.markdown("**Current Snapshot Edges**")
        c_e.dataframe(pd.Series(s_counts["edges"], name="count").rename_axis("type").reset_index(), hide_index=True, width="stretch")

        earlier = [m for m in snapshots.list_snapshots() if m < ctx.month]
        if earlier:
            prev = st.selectbox("Compare graph topology with", earlier[::-1], key="kg_prev_month")
            prev_g = _load_graph(prev, graph.cache_key(prev))
            cmp_df = q.compare((prev_g[0], prev_g[1]), (nodes, edges))
            st.dataframe(cmp_df.rename(columns={"before": prev, "after": ctx.month}), hide_index=True, width="stretch")
        else:
            st.info("Add another snapshot month to compare graph growth.")
