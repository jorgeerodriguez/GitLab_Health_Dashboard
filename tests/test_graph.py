import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gitlab_web import graph, graph_queries as q, snapshots  # noqa: E402

TOML = '''[bots]
usernames = ["botty"]
[outside]
usernames = []
[people]
"Ann A" = ["ann", "ann@x.com"]
"Bob B" = ["bob"]
'''


def sig(person, project, kind, ref, ts="2026-12-01T00:00:00Z", topics=("hcl",)):
    return {"person": person, "display_name": person, "project": project, "kind": kind, "timestamp": ts,
            "weight_units": 1.0, "topics": list(topics), "ref": ref}


@pytest.fixture
def snap(tmp_path, monkeypatch):
    ident = tmp_path / "identities.toml"; ident.write_text(TOML)
    monkeypatch.setattr(graph, "IDENTITIES_FILE", ident)
    data = tmp_path / "data"; d = data / "2031-01"; d.mkdir(parents=True)
    P = "audacy-inc/devops/terraform/p1"
    con = ([sig("ann", P, "mr_merged", f"!{i}") for i in range(1, 7)] + [sig("ann@x.com", P, "commit", "abc")]
           + [sig("bob", P, "mr_merged", "!10"), sig("bob", P, "mr_review", "!1"), sig("bob", P, "mr_review", "!2"),
              sig("bob", P, "mr_review", "!10"),            # self-review: must not create an APPROVED edge
              sig("ann", P, "mr_review", "!10"), sig("botty", P, "mr_comment", "!1"), sig("newperson", P, "commit", "z")]
           + [sig("ann", P, "codeowner", "CODEOWNERS", topics=("dir:x",))])
    (d / "sme_cache.json").write_text(json.dumps({"projects": {P: {"topics": ["hcl"]}}, "contributions": con}))
    mrs = pd.DataFrame([
        dict(repo="r1", repo_path="audacy-inc/gcp/r1", env="prod", iid=i, title="t", state="merged", author="ann", merged_by="ann",
             jira_key="JIRA-1", created_at=f"2026-12-0{i}T00:00:00Z", lead_time_hours=1.0, url="u") for i in (1, 2)] +
        [dict(repo="r2", repo_path="audacy-inc/gcp/r2", env="dev", iid=1, title="t", state="merged", author="bob", merged_by="ann",
              jira_key="JIRA-1", created_at="2026-12-05T00:00:00Z", lead_time_hours=2.0, url="u")])
    grants = pd.DataFrame([
        dict(repo="r1", iid=1, action="added", role="roles/owner", risk_tier="high", member="serviceAccount:a@p.iam.gserviceaccount.com", member_type="service_account", created_at="2026-12-01"),
        dict(repo="r2", iid=1, action="added", role="roles/iam.serviceAccountUser", risk_tier="high", member="serviceAccount:a@p.iam.gserviceaccount.com", member_type="service_account", created_at="2026-12-05"),
        dict(repo="r1", iid=2, action="added", role="(outside diff context)", risk_tier="medium", member="user:x@y.com", member_type="user", created_at="2026-12-02"),
        dict(repo="r1", iid=2, action="added", role="roles/viewer", risk_tier="low", member="(not in diff)", member_type="unknown", created_at="2026-12-02")])
    mrs.to_csv(tmp_path / "m.csv", index=False); grants.to_csv(tmp_path / "g.csv", index=False)
    snapshots.import_files("2031-01", {"iam_mrs": tmp_path / "m.csv", "iam_grants": tmp_path / "g.csv"}, data_dir=data)
    return data


def test_people_are_merged_and_bots_separated(snap):
    n, e, meta = graph.ensure("2031-01", snap)
    assert "person:Ann A" in set(n.node_id) and "person:ann@x.com" not in set(n.node_id)   # alias merged
    assert n[n.node_id == "bot:botty"].type.iloc[0] == "bot"
    assert meta["stats"]["unmapped_people"] == 1                                            # "newperson"
    authored = e[(e.type == "AUTHORED") & (e.src == "person:Ann A")].weight.iloc[0]
    assert authored == 6


def test_review_edges_join_to_the_mr_author_and_skip_self_review(snap):
    n, e, _ = graph.ensure("2031-01", snap)
    ap = e[e.type == "APPROVED"]
    assert set(zip(ap.src, ap.dst, ap.weight)) == {("person:Bob B", "person:Ann A", 2.0), ("person:Ann A", "person:Bob B", 1.0)}
    assert len(e[e.type == "COMMENTED"]) == 1 and e[e.type == "COMMENTED"].src.iloc[0] == "bot:botty"


def test_placeholder_grants_are_left_out_and_counted(snap):
    n, e, meta = graph.ensure("2031-01", snap)
    assert meta["stats"]["iam_grants_unresolved"] == 2 and len(e[e.type == "GRANT"]) == 2


def test_cached_until_inputs_change(snap):
    _, _, m1 = graph.ensure("2031-01", snap)
    _, _, m2 = graph.ensure("2031-01", snap)
    assert m1["built_at"] == m2["built_at"]
    (snap / "2031-01" / "sme_cache.json").write_text(json.dumps({"projects": {}, "contributions": []}))
    _, _, m3 = graph.ensure("2031-01", snap)
    assert m3["stats"].get("sme_signals") == 0


def test_queries(snap):
    n, e, _ = graph.ensure("2031-01", snap)
    li = q.leave_impact(n, e, "person:Ann A", threshold=0.6, min_total=3)
    assert len(li["Merged most of a project's MRs"]) == 1 and li["Sole CODEOWNER"].shape[0] == 1
    tc = q.ticket_chains(n, e)
    assert tc.iloc[0].ticket == "JIRA-1" and tc.iloc[0].repos == 2 and tc.iloc[0].mrs == 3
    rr = q.risky_reach(n, e, min_repos=2)
    assert len(rr) == 1 and rr.iloc[0].repos == 2
    assert q.connection(n, e, "person:Ann A", "person:Bob B")[0][1] == "APPROVED"
    dot, tab = q.neighbourhood_dot(n, e, "person:Ann A", hide_people=True)
    assert "Bob B" not in dot and "(person)" in dot
