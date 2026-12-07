"""The SME logic must reproduce the figures published in the 2026-11-15 report.

Skipped unless data/2026-11 and the reference scorecard are present (both are local-only files).
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gitlab_web import sme, snapshots  # noqa: E402
from gitlab_web.identities import load_identities  # noqa: E402
from gitlab_web.paths import IDENTITIES_FILE  # noqa: E402

REF = ROOT / "data" / "2026-11" / "reference_scorecard_2026-11-15.csv"
pytestmark = pytest.mark.skipif(not (REF.exists() and snapshots.has("2026-11", "sme")), reason="local data missing")


@pytest.fixture(scope="module")
def summary():
    return sme.summarize(snapshots.read("2026-11", "sme"), load_identities(IDENTITIES_FILE))


def test_person_scorecard_matches_published(summary):
    ref = pd.read_csv(REF).set_index("person")
    got = summary.scorecard.set_index("person")
    assert set(got.index) == set(ref.index)
    for col_got, col_ref in [("projects", "projects"), ("mrs", "mrs"), ("commits", "commits"),
                             ("approvals", "approvals"), ("review_comments", "review_comments"),
                             ("rank1_projects", "rank1_projects")]:
        assert (got[col_got] == ref[col_ref].reindex(got.index)).all(), col_got
    assert ((got.score - ref.score.reindex(got.index)).abs() < 0.2).all()


def test_published_headline_numbers(summary):
    m = summary.metrics
    assert m["review_comments"] == 707 and m["approvals"] == 2417
    assert m["bot_comments"] == 974
    assert m["no_approval_projects"] == 13
    assert (m["stale_projects"], m["projects_with_activity"]) == (34, 186)
