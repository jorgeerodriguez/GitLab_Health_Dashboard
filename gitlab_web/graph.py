"""Knowledge graph built from a monthly snapshot.

Nodes: person, bot, outside, project, topic, ticket, mr (IAM merge request), member, role.
Edges (src -> dst, aggregated, with a weight and a JSON props column):
  AUTHORED     person -> project   merged MRs                 (SME cache)
  COMMITTED    person -> project   commits
  REVIEWED_ON  person -> project   approvals given
  APPROVED     reviewer -> author  approvals                  (review joined to the MR's author)
  COMMENTED    commenter -> author review comments
  OWNS         person -> project   CODEOWNERS entries
  HAS_TOPIC    project -> topic    contribution weight
  AUTHORED_MR  person -> mr        IAM merge request authored
  MERGED_MR    person -> mr        IAM merge request merged
  IN_REPO      mr -> project       the Terragrunt repo the MR changed
  FOR_TICKET   mr -> ticket        Jira key
  GRANT/REVOKE member -> role      IAM grant change seen in a diff (props: repo_path, risk, mrs)

The SME cache is not limited to the top 5 contributors per project, so the graph sees
everyone. IAM repos (audacy-inc/gcp) and SME projects (audacy-inc/devops) are different
projects; a person is what connects the two worlds.
"""

import json
from datetime import datetime, timezone

import pandas as pd

from . import snapshots
from .identities import Identities, load_identities, norm
from .paths import DATA_DIR, IDENTITIES_FILE

GRAPH_VERSION = 1
NODE_FILE, EDGE_FILE, META_FILE = "graph_nodes.parquet", "graph_edges.parquet", "graph_meta.json"
_SKIP_TOPIC_PREFIX = ("dir:", "owns:")


def _is_placeholder(v: object) -> bool:
    return not isinstance(v, str) or v.startswith("(") or not v.strip()


class _Builder:
    def __init__(self, ident: Identities, month: str):
        self.ident, self.month = ident, month
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self._pcache: dict[tuple, str] = {}

    def node(self, nid: str, ntype: str, label: str, **props) -> str:
        n = self.nodes.setdefault(nid, {"node_id": nid, "type": ntype, "label": label, "month": self.month, "props": {}})
        n["props"].update({k: v for k, v in props.items() if v is not None})
        return nid

    def person(self, username: object, display: object = None) -> str:
        key = (str(username), str(display))
        if key in self._pcache:
            return self._pcache[key]
        kind, person = self.ident.classify(username, display or username)
        if kind == "person":
            nid = self.node(f"person:{person}", "person", person)
        elif kind == "bot":
            nid = self.node(f"bot:{norm(username)}", "bot", str(display or username))
        elif kind == "outside":
            nid = self.node(f"outside:{norm(username)}", "outside", str(display or username))
        else:   # not in identities.toml: its own person, flagged so the Snapshots page can prompt a mapping
            nid = self.node(f"person:{norm(username)}", "person", str(display or username), unmapped=True)
        self._pcache[key] = nid
        return nid

    def edge(self, src: str, dst: str, etype: str, weight: float = 1.0, **props) -> None:
        self.edges.append({"src": src, "dst": dst, "type": etype, "weight": float(weight), "month": self.month,
                           "props": {k: v for k, v in props.items() if v is not None}})


def _add_sme(b: _Builder, cache_path) -> dict:
    data = json.loads(cache_path.read_text())
    con = pd.DataFrame(data["contributions"])
    if con.empty:
        return {"sme_signals": 0}
    con["pid"] = [b.person(u, d) for u, d in zip(con["person"], con.get("display_name", con["person"]))]
    for proj in con["project"].unique():
        short = proj.removeprefix("audacy-inc/devops/")
        b.node(f"project:{proj}", "project", short, domain="sme", path=proj)

    def agg(kind):
        return con[con.kind == kind]

    for etype, kind in (("AUTHORED", "mr_merged"), ("COMMITTED", "commit"), ("REVIEWED_ON", "mr_review"), ("OWNS", "codeowner")):
        g = agg(kind).groupby(["pid", "project"]).agg(n=("ref", "size"), last=("timestamp", "max")).reset_index()
        for r in g.itertuples():
            b.edge(r.pid, f"project:{r.project}", etype, r.n, last=r.last)

    authors = agg("mr_merged").drop_duplicates(["project", "ref"])[["project", "ref", "pid"]].rename(columns={"pid": "author"})
    for etype, kind in (("APPROVED", "mr_review"), ("COMMENTED", "mr_comment")):
        j = agg(kind).merge(authors, on=["project", "ref"], how="inner")
        j = j[j.pid != j.author]
        g = j.groupby(["pid", "author"]).agg(n=("ref", "size"), projects=("project", "nunique"), last=("timestamp", "max")).reset_index()
        for r in g.itertuples():
            b.edge(r.pid, r.author, etype, r.n, projects=int(r.projects), last=r.last)

    t = con[["project", "topics", "weight_units"]].explode("topics").dropna(subset=["topics"])
    t = t[~t.topics.str.startswith(_SKIP_TOPIC_PREFIX)]
    for r in t.groupby(["project", "topics"]).weight_units.sum().reset_index().itertuples():
        b.node(f"topic:{r.topics}", "topic", r.topics)
        b.edge(f"project:{r.project}", f"topic:{r.topics}", "HAS_TOPIC", r.weight_units)
    ex = con[con.kind.isin(["commit", "mr_merged"])]
    proj_topics = {k: set(v.get("topics") or []) for k, v in data["projects"].items()}
    deep = [any(t not in proj_topics.get(p, ()) and not t.startswith(("pe:", "dir:", "owns:")) for t in ts)
            for ts, p in zip(ex.topics, ex.project)]
    return {"sme_signals": len(con), "sme_people": int(con.person.nunique()),
            "deep_topic_share": round(sum(deep) / len(deep), 3) if deep else 0.0}


def _add_iam(b: _Builder, mrs: pd.DataFrame, grants: pd.DataFrame) -> dict:
    path_of = dict(zip(mrs.repo, mrs.repo_path))
    for r in mrs.itertuples():
        mid = f"mr:{r.repo}!{r.iid}"
        b.node(mid, "mr", f"{r.repo}!{r.iid}", env=r.env, state=r.state, title=str(r.title)[:140], created=r.created_at,
               lead_hours=None if pd.isna(r.lead_time_hours) else float(r.lead_time_hours), url=r.url, repo=r.repo)
        proj = b.node(f"project:{r.repo_path}", "project", r.repo, domain="iam", path=r.repo_path)
        b.edge(mid, proj, "IN_REPO")
        if isinstance(r.author, str):
            b.edge(b.person(r.author), mid, "AUTHORED_MR")
        if isinstance(r.merged_by, str):
            b.edge(b.person(r.merged_by), mid, "MERGED_MR")
        if isinstance(r.jira_key, str):
            b.edge(mid, b.node(f"ticket:{r.jira_key}", "ticket", r.jira_key), "FOR_TICKET")

    real = grants[~grants.member.map(_is_placeholder) & ~grants.role.map(_is_placeholder)].copy()
    real["repo_path"] = real.repo.map(path_of)
    real["mr"] = real.repo + "!" + real.iid.astype(str)
    for r in real.groupby(["member", "role", "action", "repo_path"]).agg(
            n=("mr", "size"), mrs=("mr", lambda s: sorted(set(s))[:10]), risk=("risk_tier", "first"),
            last=("created_at", "max"), mtype=("member_type", "first")).reset_index().itertuples():
        m = b.node(f"member:{r.member}", "member", r.member, member_type=r.mtype)
        ro = b.node(f"role:{r.role}", "role", r.role, risk_tier=r.risk)
        b.edge(m, ro, "GRANT" if r.action == "added" else "REVOKE", r.n, repo_path=r.repo_path, risk=r.risk, mrs=r.mrs, last=r.last)
    return {"iam_mrs": len(mrs), "iam_grants": len(grants), "iam_grants_resolved": len(real),
            "iam_grants_unresolved": len(grants) - len(real)}


def build(month: str, data_dir=DATA_DIR) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    b = _Builder(load_identities(IDENTITIES_FILE), month)
    stats: dict = {}
    cache = snapshots.snapshot_dir(month, data_dir) / "sme_cache.json"
    if cache.exists():
        stats |= _add_sme(b, cache)
    if snapshots.has(month, "iam_mrs", data_dir) and snapshots.has(month, "iam_grants", data_dir):
        stats |= _add_iam(b, snapshots.read(month, "iam_mrs", data_dir), snapshots.read(month, "iam_grants", data_dir))
    nodes = pd.DataFrame(b.nodes.values(), columns=["node_id", "type", "label", "month", "props"])
    edges = pd.DataFrame(b.edges, columns=["src", "dst", "type", "weight", "month", "props"])
    for df in (nodes, edges):
        df["props"] = df["props"].map(lambda p: json.dumps(p, default=str))
    stats["unmapped_people"] = int(sum(1 for n in b.nodes.values() if n["props"].get("unmapped")))
    return nodes, edges, stats


def _stamp(month: str, data_dir=DATA_DIR) -> dict:
    d = snapshots.snapshot_dir(month, data_dir)
    cache = d / "sme_cache.json"
    return {"graph_version": GRAPH_VERSION, "snapshot_version": snapshots.version(month, data_dir),
            "cache_mtime": cache.stat().st_mtime if cache.exists() else 0.0,
            "identities_mtime": IDENTITIES_FILE.stat().st_mtime if IDENTITIES_FILE.exists() else 0.0}


def cache_key(month: str, data_dir=DATA_DIR) -> tuple:
    """Changes whenever the graph's inputs change; use it to key UI caches."""
    return tuple(_stamp(month, data_dir).values())


def ensure(month: str, data_dir=DATA_DIR, force: bool = False) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Load the month's graph, rebuilding it first if it is missing or the inputs changed."""
    d = snapshots.snapshot_dir(month, data_dir)
    meta_f, stamp = d / META_FILE, _stamp(month, data_dir)
    if not force and meta_f.exists() and (d / NODE_FILE).exists() and (d / EDGE_FILE).exists():
        meta = json.loads(meta_f.read_text())
        if all(meta.get(k) == v for k, v in stamp.items()):
            return pd.read_parquet(d / NODE_FILE), pd.read_parquet(d / EDGE_FILE), meta
    nodes, edges, stats = build(month, data_dir)
    nodes.to_parquet(d / NODE_FILE, index=False)
    edges.to_parquet(d / EDGE_FILE, index=False)
    meta = {**stamp, "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stats": stats,
            "nodes": len(nodes), "edges": len(edges)}
    meta_f.write_text(json.dumps(meta, indent=2))
    return nodes, edges, meta
