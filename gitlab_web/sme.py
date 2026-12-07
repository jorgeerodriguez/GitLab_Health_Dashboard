"""SME / contributor analysis over the `sme_report.csv` export.

Rules that used to live only in a chat are code here:
  * accounts of one person are merged through identities.toml;
  * bots and outside accounts are excluded from people rankings;
  * the export lists only the top 5 contributors per project, so every total is a minimum.
"""

from dataclasses import dataclass

import pandas as pd

from .identities import Identities

SINGLE_OWNER_SHARE = 70.0   # % of a project's expertise held by one person
STALE_DAYS = 90             # project with no activity for this long
INACTIVE_PERSON_DAYS = 45   # person with no activity for this long
NO_COMMENT_MIN_APPROVALS = 30
HEAVY_SHIPPER_MIN_MRS = 50
HEAVY_SHIPPER_MAX_APPROVALS_PER_MR = 0.1
LARGE_MR_COMMITS = 2.0
LARGE_MR_MIN_MRS = 5

_PARSE = {
    "mrs": r"(\d+) MRs? merged",
    "commits": r"(\d+) commits?",
    "approvals": r"(\d+) MR approvals?",
    "comments": r"(\d+) review comments?",
    "last_active_days": r"last active (\d+)d",
    "months_active": r"active (\d+) mo",
}


def parse_rows(raw: pd.DataFrame, ident: Identities) -> pd.DataFrame:
    """Project-level rows with the counts parsed out of the `why` text and identities resolved."""
    p = raw[raw["context"].str.startswith("project:")].copy()
    for col, pat in _PARSE.items():
        p[col] = p["why"].str.extract(pat)[0].astype(float)
    for col in ("mrs", "commits", "approvals", "comments"):
        p[col] = p[col].fillna(0)
    resolved = [ident.classify(u, n) for u, n in zip(p["username"], p["name"])]
    p["kind"] = [k for k, _ in resolved]
    p["person"] = [x for _, x in resolved]
    p["project"] = p["context"].str.removeprefix("project:")
    return p


def humans(rows: pd.DataFrame) -> pd.DataFrame:
    return rows[rows["kind"].isin(["person", "unmapped"])]


def scorecard(rows: pd.DataFrame) -> pd.DataFrame:
    h = humans(rows)
    sc = h.groupby("person").agg(
        projects=("project", "nunique"), mrs=("mrs", "sum"), commits=("commits", "sum"),
        approvals=("approvals", "sum"), review_comments=("comments", "sum"), score=("score", "sum"),
        last_active_days=("last_active_days", "min"), months_active=("months_active", "max"),
        rank1_projects=("rank", lambda s: int((s == 1).sum())),
    )
    sc["approvals_per_mr"] = (sc.approvals / sc.mrs).where(sc.mrs > 0)
    sc["comments_per_approval"] = (sc.review_comments / sc.approvals).where(sc.approvals > 0)
    sc["commits_per_mr"] = (sc.commits / sc.mrs).where(sc.mrs > 0)
    return sc.sort_values("score", ascending=False).reset_index()


def project_table(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per project: who owns it, how concentrated, merges/approvals, last activity."""
    h = humans(rows)
    shares = h.groupby(["project", "person"]).share_pct.sum().reset_index()
    top = shares.sort_values("share_pct", ascending=False).groupby("project").head(1)
    top = top.rename(columns={"person": "owner", "share_pct": "owner_share"}).set_index("project")
    agg = h.groupby("project").agg(mrs=("mrs", "sum"), approvals=("approvals", "sum"))
    last = rows.groupby("project").last_active_days.min().rename("last_active_days")
    out = agg.join(top).join(last, how="outer").reset_index()
    out["short"] = out["project"].str.removeprefix("audacy-inc/devops/")
    return out


def topic_leaders(raw: pd.DataFrame, ident: Identities, top_n: int = 3) -> pd.DataFrame:
    t = raw[raw["context"].str.startswith("topic:")].copy()
    t["person"] = [ident.classify(u, n)[1] for u, n in zip(t["username"], t["name"])]
    t["topic"] = t["context"].str.removeprefix("topic:")
    t = t[t["rank"] <= top_n]
    t["label"] = t["person"] + " (" + t["share_pct"].round(1).astype(str) + "%)"
    return t.pivot(index="topic", columns="rank", values="label").rename(columns=lambda r: f"#{r}").reset_index()


@dataclass
class SmeSummary:
    scorecard: pd.DataFrame
    projects: pd.DataFrame
    metrics: dict
    lists: dict  # named lists behind the findings


def summarize(raw: pd.DataFrame, ident: Identities) -> SmeSummary:
    rows = parse_rows(raw, ident)
    sc = scorecard(rows)
    pt = project_table(rows)
    bot_comments = float(rows.loc[rows.kind == "bot", "comments"].sum())

    people_comments = sc.review_comments.sum()
    top2 = sc.review_comments.nlargest(2).sum()
    single = pt[pt.owner_share >= SINGLE_OWNER_SHARE].sort_values("owner_share", ascending=False)
    no_appr = pt[(pt.mrs > 0) & (pt.approvals == 0)]
    with_activity = pt[pt.last_active_days.notna()]
    stale = with_activity[with_activity.last_active_days > STALE_DAYS]
    no_comment = sc[(sc.approvals >= NO_COMMENT_MIN_APPROVALS) & (sc.review_comments == 0)]
    heavy = sc[(sc.mrs >= HEAVY_SHIPPER_MIN_MRS) & (sc.approvals_per_mr < HEAVY_SHIPPER_MAX_APPROVALS_PER_MR)]
    inactive = sc[sc.last_active_days > INACTIVE_PERSON_DAYS]
    large = sc[(sc.commits_per_mr >= LARGE_MR_COMMITS) & (sc.mrs >= LARGE_MR_MIN_MRS)]
    owner_counts = single.owner.value_counts()

    metrics = {
        "people": len(sc), "projects": len(pt),
        "mrs_merged": float(sc.mrs.sum()), "approvals": float(sc.approvals.sum()),
        "review_comments": float(people_comments), "bot_comments": bot_comments,
        "comments_per_100_approvals": float(100 * people_comments / sc.approvals.sum()),
        "top2_comment_share": float(100 * top2 / people_comments) if people_comments else 0.0,
        "single_owner_projects": len(single),
        "top_owner_projects": int(owner_counts.iloc[0]) if len(owner_counts) else 0,
        "no_approval_projects": len(no_appr),
        "stale_projects": len(stale), "projects_with_activity": len(with_activity),
        "no_comment_approvers": len(no_comment), "heavy_shippers": len(heavy),
        "inactive_people": len(inactive), "large_mr_people": len(large),
        "unmapped_identities": int((rows.kind == "unmapped").sum()),
    }
    lists = {
        "single_owner": single, "no_approval": no_appr, "stale": stale,
        "no_comment": no_comment, "heavy_shippers": heavy, "inactive": inactive, "large_mr": large,
        "owner_counts": owner_counts,
        "top_commenters": sc.nlargest(2, "review_comments"),
        "unmapped": rows[rows.kind == "unmapped"][["username", "name", "project"]],
    }
    return SmeSummary(sc, pt, metrics, lists)
