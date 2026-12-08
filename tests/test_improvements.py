"""Tests for Phase 1–4 improvements: retry fast-fail, full sme_cache engine, IAM HCL/YAML parser,
identity updates, Team-view zero-PII guarantees, and headless Streamlit portal execution.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

import gitlab
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from GitLab_IAM_Report import extract_iam_bindings_from_text  # noqa: E402
from gitlab_pulse.client import _call_with_retries, is_retryable_exception  # noqa: E402
from gitlab_web import graph_queries, identities, iam, metrics, report_html, sa, sme  # noqa: E402


def test_call_with_retries_fast_fails_403_and_retries_500():
    calls_403 = 0

    def _forbidden():
        nonlocal calls_403
        calls_403 += 1
        raise gitlab.exceptions.GitlabListError(error_message="Forbidden", response_code=403)

    with pytest.raises(gitlab.exceptions.GitlabListError):
        _call_with_retries(_forbidden, retries=3, backoff=0.01)
    assert calls_403 == 1  # never retried!

    calls_500 = 0

    def _flaky_500():
        nonlocal calls_500
        calls_500 += 1
        if calls_500 < 3:
            raise gitlab.exceptions.GitlabGetError(error_message="Server Error", response_code=500)
        return "ok"

    assert _call_with_retries(_flaky_500, retries=3, backoff=0.01) == "ok"
    assert calls_500 == 3
    assert not is_retryable_exception(gitlab.exceptions.GitlabAuthenticationError("bad token", response_code=401))


def test_sme_summarize_cache_merges_aliases_and_caps_codeowners():
    ident = identities.Identities(
        people={"alice": "Alice Smith", "alice@corp.com": "Alice Smith", "bob": "Bob Jones"},
        bots={"ci-bot"},
        outside={"ext-contractor"},
        raw_people={"Alice Smith": ["alice", "alice@corp.com"], "Bob Jones": ["bob"]},
    )
    cache_data = {
        "generated_at": "2026-12-15T00:00:00+00:00",
        "projects": {"audacy-inc/devops/tf-core": {"web_url": "https://gitlab.com/audacy-inc/devops/tf-core"}},
        "contributions": [
            # Alice via two aliases on the same project
            {"person": "alice", "display_name": "Alice", "project": "audacy-inc/devops/tf-core", "kind": "mr_merged",
             "timestamp": "2026-12-10T00:00:00+00:00", "weight_units": 1.0, "topics": ["terraform"], "ref": "!1"},
            {"person": "alice@corp.com", "display_name": "Alice S", "project": "audacy-inc/devops/tf-core", "kind": "commit",
             "timestamp": "2026-12-11T00:00:00+00:00", "weight_units": 50.0, "topics": ["terraform"], "ref": "sha1"},
            # Multiple CODEOWNERS lines for Alice in the same project must count ONCE (codeowner_projects == 1)
            {"person": "alice", "display_name": "Alice", "project": "audacy-inc/devops/tf-core", "kind": "codeowner",
             "timestamp": "2026-12-15T00:00:00+00:00", "weight_units": 1.0, "topics": ["owns:/a"], "ref": "CODEOWNERS"},
            {"person": "alice", "display_name": "Alice", "project": "audacy-inc/devops/tf-core", "kind": "codeowner",
             "timestamp": "2026-12-15T00:00:00+00:00", "weight_units": 1.0, "topics": ["owns:/b"], "ref": "CODEOWNERS"},
            {"person": "alice", "display_name": "Alice", "project": "audacy-inc/devops/tf-core", "kind": "codeowner",
             "timestamp": "2026-12-15T00:00:00+00:00", "weight_units": 1.0, "topics": ["owns:/c"], "ref": "CODEOWNERS"},
            # Bob reviews Alice's MR
            {"person": "bob", "display_name": "Bob", "project": "audacy-inc/devops/tf-core", "kind": "mr_review",
             "timestamp": "2026-12-10T01:00:00+00:00", "weight_units": 1.0, "topics": ["terraform"], "ref": "!1"},
            # Bot comment counted in bot_comments, excluded from people
            {"person": "ci-bot", "display_name": "CI Bot", "project": "audacy-inc/devops/tf-core", "kind": "mr_comment",
             "timestamp": "2026-12-10T01:05:00+00:00", "weight_units": 1.0, "topics": ["terraform"], "ref": "!1"},
        ],
    }
    res = sme.summarize_cache(cache_data, ident, target_month="2026-12")
    sc = res.scorecard.set_index("person")
    assert set(sc.index) == {"Alice Smith", "Bob Jones"}
    assert sc.loc["Alice Smith", "codeowner_projects"] == 1
    assert sc.loc["Alice Smith", "score"] < 25.0  # 10 (codeowner once) + ~5 (MR) + ~1.1 (commit), NOT 30+ from 3 CODEOWNERS lines
    assert res.metrics["bot_comments"] == 1.0
    assert res.metrics["month_mrs_merged"] == 1.0
    assert res.projects.iloc[0]["bus_factor"] == 1


def test_topic_leaders_excludes_bots_merges_aliases_and_anonymizes():
    ident = identities.Identities(
        people={"a1": "Alice Smith", "a2": "Alice Smith", "b1": "Bob Jones"},
        bots={"renovate"},
    )
    raw = pd.DataFrame([
        {"context": "topic:terraform", "rank": 1, "username": "renovate", "name": "Renovate Bot", "score": 90.0, "share_pct": 50.0},
        {"context": "topic:terraform", "rank": 2, "username": "a1", "name": "Alice", "score": 40.0, "share_pct": 25.0},
        {"context": "topic:terraform", "rank": 3, "username": "a2", "name": "Alice 2", "score": 30.0, "share_pct": 15.0},
        {"context": "topic:terraform", "rank": 4, "username": "b1", "name": "Bob", "score": 20.0, "share_pct": 10.0},
    ])
    named_df = sme.topic_leaders(raw, ident, top_n=3, named=True)
    assert "Renovate" not in named_df.iloc[0]["#1"]
    assert named_df.iloc[0]["#1"] == "Alice Smith (40.0%)"
    assert named_df.iloc[0]["#2"] == "Bob Jones (10.0%)"

    team_df = sme.topic_leaders(raw, ident, top_n=3, named=False)
    assert "Alice" not in team_df.to_string()
    assert "Leader #1 (40.0%)" == team_df.iloc[0]["#1"]


def test_extract_iam_bindings_hcl_and_yaml_resolves_locals_and_skips_mocks():
    hcl_text = '''
    locals {
      app_sa = "serviceAccount:my-app@prod-proj.iam.gserviceaccount.com"
    }
    mock_outputs = {
      bindings = {
        "roles/owner" = ["user:fake@mock.com"]
      }
    }
    inputs = {
      bindings = {
        "roles/secretmanager.secretAccessor" = [
          "group:platform@audacy.com",
          "group:data@audacy.com",
          "group:SRE@audacy.com",
          "group:ops@audacy.com",
          "${local.app_sa}",
        ]
      }
    }
    '''
    bindings = extract_iam_bindings_from_text(hcl_text, "terragrunt.hcl")
    assert ("roles/secretmanager.secretAccessor", "serviceAccount:my-app@prod-proj.iam.gserviceaccount.com") in bindings
    assert ("roles/secretmanager.secretAccessor", "group:ops@audacy.com") in bindings
    assert ("roles/owner", "user:fake@mock.com") not in bindings

    yaml_text = """
    bindings:
      - role: roles/bigquery.dataViewer
        members:
          - group:analytics@audacy.com
          - user:jane.doe@audacy.com
    """
    y_bindings = extract_iam_bindings_from_text(yaml_text, "bindings.yaml")
    assert ("roles/bigquery.dataViewer", "group:analytics@audacy.com") in y_bindings
    assert ("roles/bigquery.dataViewer", "user:jane.doe@audacy.com") in y_bindings


def test_identity_updates_round_trip(tmp_path):
    p = tmp_path / "identities.toml"
    p.write_text('[bots]\nusernames = []\n[outside]\nusernames = []\n[people]\n"Alice Smith" = ["alice"]\n')
    n = identities.apply_identity_updates(p, [
        {"username": "alice@corp.com", "action": "person", "target": "Alice Smith"},
        {"username": "dep-bot", "action": "bot", "target": ""},
    ])
    assert n == 2
    assert (tmp_path / "identities.toml.bak").exists()
    loaded = identities.load_identities(p)
    assert loaded.classify("alice@corp.com", "") == ("person", "Alice Smith")
    assert loaded.classify("dep-bot", "") == ("bot", "dep-bot")


def test_team_report_and_helpers_never_leak_names_or_personal_emails():
    assert sa.mask_identity_for_team("user:john.doe@audacy.com", "user") == "user:j***@audacy.com"
    assert sa.mask_identity_for_team("sa-runner@my-proj.iam.gserviceaccount.com", "gcp_service_account") == "sa-runner@my-proj.iam.gserviceaccount.com"

    # Synthetic report containing named findings & personal user: grants
    mrs = pd.DataFrame([{
        "repo": "iam-prod", "repo_path": "audacy-inc/gcp/iam-prod", "env": "prod", "iid": 7,
        "title": "Add access", "state": "merged", "author": "jdoe", "merged_by": "jdoe",
        "jira_key": "IAM-1", "created_at": "2026-12-03T00:00:00Z", "merged_at": "2026-12-03T02:00:00Z",
        "lead_time_hours": 2.0, "review_comments": 0, "url": "https://gitlab.com/x",
    }])
    grants = pd.DataFrame([{
        "repo": "iam-prod", "env": "prod", "iid": 7, "jira_key": "IAM-1", "state": "merged",
        "created_at": "2026-12-03T00:00:00Z", "merged_at": "2026-12-03T02:00:00Z", "author": "jdoe",
        "action": "added", "role": "roles/owner", "risk_tier": "high",
        "member": "user:john.doe@audacy.com", "member_type": "user", "file": "terragrunt.hcl", "url": "https://gitlab.com/x",
    }])
    iam_sum = iam.summarize(mrs, grants, target_month="2026-12")
    rep = metrics.ExecReport(
        month="2026-12",
        kpis=[metrics.Kpi("k1", "Prod self-merge", 100.0, "pct", "IAM", "down", "def", 50.0, "2026-11", history=[("2026-11", 50.0), ("2026-12", 100.0)])],
        findings=[metrics.Finding("SME", "high", "Single owner", "John Doe owns 9 repos.", "One contributor owns 9 repos.", "Pair John Doe.", "Pair a second maintainer.")],
        sources={"iam": "2026-12-03"},
        iam=iam_sum,
    )
    team_html = report_html.render(rep, named=False)
    team_md = report_html.render_markdown_digest(rep, named=False)
    assert "John Doe" not in team_html and "John Doe" not in team_md
    assert "john.doe@audacy.com" not in team_html
    assert "user:j***@audacy.com" in team_html
    assert "<svg" in team_html

    named_html = report_html.render(rep, named=True)
    assert "John Doe" in named_html and "user:john.doe@audacy.com" in named_html


def test_review_matrix_anonymizes_in_team_mode():
    nodes = pd.DataFrame([
        {"node_id": "person:Alice", "type": "person", "label": "Alice Secret", "month": "2026-12", "props": "{}"},
        {"node_id": "person:Bob", "type": "person", "label": "Bob Secret", "month": "2026-12", "props": "{}"},
    ])
    edges = pd.DataFrame([
        {"src": "person:Alice", "dst": "person:Bob", "type": "APPROVED", "weight": 8.0, "month": "2026-12", "props": "{}"},
    ])
    mat_team = graph_queries.review_matrix(nodes, edges, named=False)
    assert "Secret" not in str(list(mat_team.index)) and "Secret" not in str(list(mat_team.columns))


def test_streamlit_entrypoint_self_heals_stale_sys_modules():
    import types
    from streamlit.testing.v1 import AppTest

    sys.modules["gitlab_web"] = types.ModuleType("gitlab_web")
    sys.modules["gitlab_web.paths"] = types.ModuleType("gitlab_web.paths")
    at = AppTest.from_file(str(ROOT / "web_app" / "Executive_Report.py"), default_timeout=30)
    at.run()
    assert len(at.exception) == 0
    assert hasattr(sys.modules["gitlab_web.paths"], "SA_FINDINGS_CSV")

