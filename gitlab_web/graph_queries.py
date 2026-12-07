"""Questions asked of the knowledge graph (see graph.py for the node and edge types).

Every function takes the nodes/edges DataFrames from graph.ensure(). People-level answers carry
names; the Team view in the app uses the aggregate variants or hides those columns.
"""

import json
from html import escape

import networkx as nx
import pandas as pd

HUMAN = "person"


def _props(df: pd.DataFrame) -> pd.Series:
    return df["props"].map(json.loads)


def labels(nodes: pd.DataFrame) -> dict:
    return dict(zip(nodes.node_id, nodes.label))


def search(nodes: pd.DataFrame, text: str, types: list[str] | None = None, limit: int = 30) -> pd.DataFrame:
    n = nodes if types is None else nodes[nodes.type.isin(types)]
    hit = n[n.label.str.contains(text, case=False, regex=False) | n.node_id.str.contains(text, case=False, regex=False)]
    return hit.head(limit)[["node_id", "type", "label"]]


def _dominance(x: pd.DataFrame, pid: str, lab: dict, threshold: float, min_total: float = 3) -> pd.DataFrame:
    """x: one row per (src, dst) with a weight. Where does `pid` hold >= threshold of dst's total?"""
    cols = ["target", "mine", "total", "share", "next_best", "next_share"]
    mine = x[x.src == pid].set_index("dst").weight
    if mine.empty:
        return pd.DataFrame(columns=cols)
    tot = x.groupby("dst").weight.sum()
    others = (x[x.src != pid].sort_values("weight", ascending=False).drop_duplicates("dst")
              .set_index("dst")[["src", "weight"]].rename(columns={"src": "next_id", "weight": "next_weight"}))
    df = pd.DataFrame({"mine": mine}).join(tot.rename("total")).join(others)
    df["share"] = df.mine / df.total
    df = df[(df.share >= threshold) & (df.total >= min_total)].copy()
    df["next_best"] = df.next_id.map(lab).fillna("–")
    df["next_share"] = df.next_weight.fillna(0) / df.total
    df["target"] = df.index.map(lambda d: lab.get(d, d))
    return df.reset_index(drop=True)[cols].sort_values("share", ascending=False)


def leave_impact(nodes: pd.DataFrame, edges: pd.DataFrame, person_id: str, threshold: float = 0.7,
                 min_total: float = 3) -> dict[str, pd.DataFrame]:
    """If `person_id` left: where they hold >= threshold of the work (on targets with >= min_total items), and who is next."""
    lab = labels(nodes)
    human = set(nodes[nodes.type == HUMAN].node_id)
    h = edges[edges.src.isin(human)]
    out = {
        "Merged most of a project's MRs": _dominance(h[h.type == "AUTHORED"], person_id, lab, threshold, min_total),
        "Give most of a project's approvals": _dominance(h[h.type == "REVIEWED_ON"], person_id, lab, threshold, min_total),
    }
    owns = h[h.type == "OWNS"]
    sole = owns.groupby("dst").src.agg(["nunique", "first"])
    sole = sole[(sole["nunique"] == 1) & (sole["first"] == person_id)]
    out["Sole CODEOWNER"] = pd.DataFrame({"target": [lab.get(d, d) for d in sole.index]})
    # IAM: who merges the prod/non-prod IAM MRs of each repo
    in_repo = edges[edges.type == "IN_REPO"][["src", "dst"]].rename(columns={"src": "mr", "dst": "repo"})
    merged = edges[(edges.type == "MERGED_MR") & edges.src.isin(human)].rename(columns={"dst": "mr"}).merge(in_repo, on="mr")
    per = merged.groupby(["src", "repo"]).size().rename("weight").reset_index().rename(columns={"repo": "dst"})
    out["Merge most of a repo's IAM MRs"] = _dominance(per, person_id, lab, threshold, min_total)
    return out


def review_concentration(nodes: pd.DataFrame, edges: pd.DataFrame, min_approvals: int = 20, share: float = 0.4,
                         min_mrs: int = 10) -> dict:
    """Pairs where one reviewer gives most of an author's approvals, and authors nobody (human) reviews."""
    lab = labels(nodes)
    human = set(nodes[nodes.type == HUMAN].node_id)
    ap = edges[(edges.type == "APPROVED") & edges.src.isin(human) & edges.dst.isin(human)].copy()
    ap["author_total"] = ap.groupby("dst").weight.transform("sum")
    ap["share"] = ap.weight / ap.author_total
    pairs = ap[(ap.weight >= min_approvals) & (ap.share >= share)].sort_values("weight", ascending=False)
    pairs = pd.DataFrame({"reviewer": pairs.src.map(lab), "author": pairs.dst.map(lab), "approvals": pairs.weight.astype(int),
                          "share_of_author_approvals": pairs.share.round(2)})
    au = edges[(edges.type == "AUTHORED") & edges.src.isin(human)].groupby("src").weight.sum()
    au = au[au >= min_mrs]
    unreviewed = au[~au.index.isin(ap.dst)]
    recv = ap.groupby("dst").weight.sum()
    cov = pd.DataFrame({"merged_mrs": au, "approvals_received": recv}).fillna(0)
    cov["approvals_per_merged_mr"] = (cov.approvals_received / cov.merged_mrs).round(2)
    cov = cov.sort_values("approvals_per_merged_mr")
    cov = pd.DataFrame({"author": cov.index.map(lab), "merged_mrs": cov.merged_mrs.astype(int).values,
                        "approvals_received": cov.approvals_received.astype(int).values,
                        "approvals_per_merged_mr": cov.approvals_per_merged_mr.values})
    return {"pairs": pairs.reset_index(drop=True), "coverage": cov,
            "unreviewed_authors": pd.DataFrame({"author": unreviewed.index.map(lab), "merged_mrs": unreviewed.values.astype(int)}),
            "n_reviewers": int(ap.src.nunique()), "n_authors": int(len(au))}


def ticket_chains(nodes: pd.DataFrame, edges: pd.DataFrame, min_repos: int = 2) -> pd.DataFrame:
    """Jira tickets whose MRs span several repos: one request, many merge requests."""
    mr = nodes[nodes.type == "mr"][["node_id", "props"]].assign(p=lambda d: _props(d))
    mr["created"] = pd.to_datetime(mr.p.map(lambda p: p.get("created")), utc=True, errors="coerce")
    mr["title"] = mr.p.map(lambda p: p.get("title", ""))
    ft = edges[edges.type == "FOR_TICKET"][["src", "dst"]].rename(columns={"src": "mr", "dst": "ticket"})
    repo = edges[edges.type == "IN_REPO"][["src", "dst"]].rename(columns={"src": "mr", "dst": "repo"})
    auth = edges[edges.type == "AUTHORED_MR"][["src", "dst"]].rename(columns={"src": "author", "dst": "mr"})
    d = ft.merge(repo, on="mr").merge(mr[["node_id", "created", "title"]].rename(columns={"node_id": "mr"}), on="mr").merge(auth, on="mr", how="left")
    lab = labels(nodes)
    g = d.groupby("ticket").agg(mrs=("mr", "nunique"), repos=("repo", "nunique"), authors=("author", "nunique"),
                                first=("created", "min"), last=("created", "max"), example=("title", "first"),
                                author_ids=("author", lambda s: sorted(set(s.dropna())))).reset_index()
    g["days"] = (g["last"] - g["first"]).dt.days
    g["ticket"] = g.ticket.str.removeprefix("ticket:")
    g["author_names"] = g.author_ids.map(lambda ids: ", ".join(lab.get(i, i) for i in ids))
    g = g[g.repos >= min_repos].sort_values(["mrs", "repos"], ascending=False)
    return g[["ticket", "mrs", "repos", "authors", "days", "example", "author_names"]].reset_index(drop=True)


def risky_reach(nodes: pd.DataFrame, edges: pd.DataFrame, member_types: tuple = ("user", "group", "service_account"),
                min_repos: int = 2) -> pd.DataFrame:
    """Members granted high-risk roles (admin, impersonation, owner/editor) across several repos."""
    g = edges[edges.type == "GRANT"].copy()
    g["p"] = _props(g)
    g = g[g.p.map(lambda p: p.get("risk") == "high")]
    g["repo"] = g.p.map(lambda p: p.get("repo_path"))
    mt = nodes.set_index("node_id").props.map(lambda s: json.loads(s).get("member_type"))
    g["member_type"] = g.src.map(mt)
    g = g[g.member_type.isin(member_types)]
    r = g.groupby("src").agg(member_type=("member_type", "first"), high_risk_roles=("dst", "nunique"),
                             repos=("repo", "nunique"), grants=("weight", "sum")).reset_index()
    r["member"] = r.src.str.removeprefix("member:")
    r["unresolved_reference"] = r.member.str.contains(r"\$\{")
    r["roles"] = r.src.map(g.groupby("src").dst.agg(lambda s: ", ".join(sorted({x.removeprefix("role:") for x in s})[:4])))
    return r[r.repos >= min_repos].sort_values(["repos", "high_risk_roles"], ascending=False)[
        ["member", "member_type", "high_risk_roles", "repos", "grants", "roles", "unresolved_reference"]].reset_index(drop=True)


def to_networkx(nodes: pd.DataFrame, edges: pd.DataFrame, skip_types: tuple = ("HAS_TOPIC",), skip_nodes: tuple = ("bot", "outside")) -> nx.Graph:
    drop = set(nodes[nodes.type.isin(skip_nodes)].node_id)
    e = edges[~edges.type.isin(skip_types) & ~edges.src.isin(drop) & ~edges.dst.isin(drop)]
    G = nx.Graph()
    for r in e.itertuples():
        if G.has_edge(r.src, r.dst):
            G[r.src][r.dst]["types"].add(r.type)
        else:
            G.add_edge(r.src, r.dst, types={r.type})
    return G


def connection(nodes: pd.DataFrame, edges: pd.DataFrame, a: str, b: str, max_hops: int = 6) -> list[tuple[str, str, str]] | None:
    """Shortest chain of relationships between two nodes: [(from_label, how, to_label), ...]."""
    G = to_networkx(nodes, edges)
    if a not in G or b not in G:
        return None
    try:
        path = nx.shortest_path(G, a, b)
    except nx.NetworkXNoPath:
        return None
    if len(path) - 1 > max_hops:
        return None
    lab = labels(nodes)
    return [(lab.get(u, u), "/".join(sorted(G[u][v]["types"])), lab.get(v, v)) for u, v in zip(path, path[1:])]


_COLOR = {"person": "#2563eb", "bot": "#94a3b8", "outside": "#94a3b8", "project": "#059669", "topic": "#d97706",
          "ticket": "#7c3aed", "mr": "#64748b", "member": "#dc2626", "role": "#0ea5e9"}


def neighbourhood_dot(nodes: pd.DataFrame, edges: pd.DataFrame, center: str, limit: int = 25, hide_people: bool = False) -> tuple[str, pd.DataFrame]:
    """DOT source for a node and its strongest neighbours, plus the neighbour table."""
    kind, lab = dict(zip(nodes.node_id, nodes.type)), labels(nodes)
    e = edges[(edges.src == center) | (edges.dst == center)].copy()
    e["other"] = e.src.where(e.dst == center, e.dst)
    e["dir"] = e.src.map(lambda s: "out" if s == center else "in")
    e = e[~e.other.map(kind).isin(["bot", "outside"])]
    e = e.sort_values("weight", ascending=False).head(limit)

    def name(nid: str) -> str:
        if hide_people and kind.get(nid) == "person":
            return "(person)"
        return lab.get(nid, nid)

    lines = ["graph G {", 'graph [overlap=false, splines=true, bgcolor="transparent"];',
             'node [style=filled, fontname="Helvetica", fontsize=11, fontcolor=white, shape=box, color="#00000000"];',
             'edge [fontname="Helvetica", fontsize=9, color="#94a3b8", fontcolor="#64748b"];']
    ids = {center: "n0"}
    for i, nid in enumerate(e.other.unique(), 1):
        ids[nid] = f"n{i}"
    for nid, k in ids.items():
        t = kind.get(nid, "?")
        lines.append(f'{k} [label="{escape(name(nid)[:40])}", fillcolor="{_COLOR.get(t, "#64748b")}"' +
                     (', penwidth=3, color="#0f172a"' if nid == center else "") + "];")
    for r in e.itertuples():
        lines.append(f'{ids[center]} -- {ids[r.other]} [label="{r.type} {r.weight:g}"];')
    lines.append("}")
    table = pd.DataFrame({"relation": e.type.values, "direction": e.dir.values, "node_type": e.other.map(kind).values,
                          "node": e.other.map(name).values, "weight": e.weight.values})
    return "\n".join(lines), table


def summary(nodes: pd.DataFrame, edges: pd.DataFrame) -> dict:
    return {"nodes": nodes.type.value_counts().to_dict(), "edges": edges.type.value_counts().to_dict()}


def compare(a: tuple[pd.DataFrame, pd.DataFrame], b: tuple[pd.DataFrame, pd.DataFrame]) -> pd.DataFrame:
    """Node and edge counts by type for two months, side by side."""
    rows = []
    for kind, ia in (("node", 0), ("edge", 1)):
        ca, cb = a[ia].type.value_counts(), b[ia].type.value_counts()
        for t in sorted(set(ca.index) | set(cb.index)):
            rows.append({"kind": kind, "type": t, "before": int(ca.get(t, 0)), "after": int(cb.get(t, 0))})
    df = pd.DataFrame(rows)
    df["change"] = df.after - df.before
    return df


def dependency_summary(nodes: pd.DataFrame, edges: pd.DataFrame, threshold: float = 0.7, min_total: float = 3) -> pd.DataFrame:
    """Per person: how many projects (SME) and IAM repos they alone dominate. One row per person with >= 1."""
    lab = labels(nodes)
    human = set(nodes[nodes.type == HUMAN].node_id)
    in_repo = edges[edges.type == "IN_REPO"][["src", "dst"]].rename(columns={"src": "mr", "dst": "repo"})
    merged = edges[(edges.type == "MERGED_MR") & edges.src.isin(human)].rename(columns={"dst": "mr"}).merge(in_repo, on="mr")
    sources = {"projects": edges[(edges.type == "AUTHORED") & edges.src.isin(human)][["src", "dst", "weight"]],
               "iam_repos": merged.groupby(["src", "repo"]).size().rename("weight").reset_index().rename(columns={"repo": "dst"})}
    out: dict[str, pd.Series] = {}
    for key, x in sources.items():
        tot = x.groupby("dst").weight.transform("sum")
        top = x[(x.weight / tot >= threshold) & (tot >= min_total)]
        out[key] = top.groupby("src").size()
    df = pd.DataFrame(out).fillna(0).astype(int)
    df["person"] = df.index.map(lab)
    df["total"] = df.projects + df.iam_repos
    return df.sort_values("total", ascending=False).reset_index(drop=True)[["person", "projects", "iam_repos", "total"]]
