"""SME / contributor analysis over `sme_cache.json` (full data, default) or `sme_report.csv` (legacy Top-5).

Rules enforced in code:
  * accounts of one person are merged through identities.toml BEFORE scoring/ranking in cache mode;
  * bots and outside accounts are excluded from people rankings and topic leaders;
  * multiple CODEOWNERS path rules in the same project count once per (person, project), preventing inflation;
  * CHAOSS bus factor (50% threshold), Gini concentration, skill matrix, and true monthly cohort flow are computed.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import re

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import normalize

from .identities import Identities

SINGLE_OWNER_SHARE = 70.0   # % of a project's expertise held by one person
BUS_FACTOR_SHARE = 0.50     # CHAOSS standard: fewest people covering >=50% of project score
STALE_DAYS = 90             # project with no activity for this long
INACTIVE_PERSON_DAYS = 45   # person with no activity for this long
NO_COMMENT_MIN_APPROVALS = 30
HEAVY_SHIPPER_MIN_MRS = 50
HEAVY_SHIPPER_MAX_APPROVALS_PER_MR = 0.1
LARGE_MR_COMMITS = 2.0
LARGE_MR_MIN_MRS = 5

DEFAULT_WEIGHTS = {
    "commit": 1.0,
    "commit_lines": 0.002,
    "mr_merged": 5.0,
    "mr_review": 3.0,
    "mr_comment": 0.5,
    "issue_closed": 2.0,
    "codeowner": 10.0,
}

SKILL_TAXONOMY: dict[str, set[str]] = {
    "Terraform / IaC": {"terraform", "hcl"},
    "Kubernetes & Helm": {"kubernetes", "helm", "gke", "eks"},
    "GitLab CI/CD": {"gitlab-ci", "ci-cd"},
    "GitOps": {"gitops"},
    "Python": {"python", "jupyter"},
    "Go": {"go"},
    "Observability": {"observability"},
    "Security & IAM": {"security", "opa"},
    "Networking": {"networking"},
    "Data & SQL": {"sql", "bigquery", "database"},
    "Containers / Docker": {"docker"},
    "Shell & Scripting": {"shell", "ansible"},
    "Frontend / TS": {"javascript", "typescript", "frontend"},
    "Docs": {"docs"},
}

_PARSE = {
    "mrs": r"(\d+) MRs? merged",
    "commits": r"(\d+) commits?",
    "approvals": r"(\d+) MR approvals?",
    "comments": r"(\d+) review comments?",
    "last_active_days": r"last active (\d+)d",
    "months_active": r"active (\d+) mo",
}


def gini_coefficient(values: np.ndarray | pd.Series) -> float:
    """Compute Gini inequality coefficient in [0, 1] for non-negative values."""
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr) & (arr >= 0)]
    if len(arr) <= 1 or arr.sum() == 0:
        return 0.0
    arr = np.sort(arr)
    n = len(arr)
    index = np.arange(1, n + 1)
    return float((2 * np.sum(index * arr)) / (n * np.sum(arr)) - (n + 1) / n)


def lorenz_curve(df: pd.DataFrame) -> pd.DataFrame:
    """Return Lorenz curve coordinates for approvals and merged MRs across contributors."""
    if df.empty:
        return pd.DataFrame({"pop_share": [0.0, 1.0], "approval_share": [0.0, 1.0], "mr_share": [0.0, 1.0]})
    n = len(df)
    pop = np.linspace(0.0, 1.0, n + 1)
    ap = np.sort(df["approvals"].fillna(0).to_numpy(dtype=float))
    mr = np.sort(df["mrs"].fillna(0).to_numpy(dtype=float))
    ap_cum = np.concatenate([[0.0], np.cumsum(ap) / max(ap.sum(), 1.0)])
    mr_cum = np.concatenate([[0.0], np.cumsum(mr) / max(mr.sum(), 1.0)])
    return pd.DataFrame({"pop_share": pop, "approval_share": ap_cum, "mr_share": mr_cum})


def _subgroup_of(project_path: str) -> str:
    trimmed = project_path.removeprefix("audacy-inc/")
    parts = trimmed.split("/")
    return "/".join(parts[:2]) if len(parts) >= 3 else parts[0]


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
    if h.empty:
        return pd.DataFrame(columns=[
            "person", "projects", "mrs", "commits", "approvals", "review_comments",
            "score", "last_active_days", "months_active", "rank1_projects",
            "approvals_per_mr", "comments_per_approval", "commits_per_mr",
        ])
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
    sorted_shares = shares.sort_values("share_pct", ascending=False)
    top = sorted_shares.groupby("project").head(1).rename(
        columns={"person": "owner", "share_pct": "owner_share"}
    ).set_index("project")
    second = (
        sorted_shares.groupby("project")
        .nth(1)
        .reset_index()
        .set_index("project")[["person", "share_pct"]]
        .rename(columns={"person": "second_owner", "share_pct": "second_share"})
        if not sorted_shares.empty else pd.DataFrame(columns=["second_owner", "second_share"])
    )

    def _bf(group_s: pd.Series) -> int:
        vals = group_s.sort_values(ascending=False)
        tot = vals.sum()
        if tot <= 0:
            return 0
        acc = 0.0
        for idx, v in enumerate(vals, 1):
            acc += v
            if acc / tot >= BUS_FACTOR_SHARE:
                return idx
        return len(vals)

    bf = shares.groupby("project")["share_pct"].apply(_bf).rename("bus_factor")
    agg = h.groupby("project").agg(
        mrs=("mrs", "sum"),
        commits=("commits", "sum"),
        approvals=("approvals", "sum"),
        review_comments=("comments", "sum"),
        contributors=("person", "nunique"),
    )
    last = rows.groupby("project").last_active_days.min().rename("last_active_days")
    out = agg.join(top).join(second).join(bf).join(last, how="outer").reset_index()
    out["short"] = out["project"].str.removeprefix("audacy-inc/devops/")
    out["subgroup"] = out["project"].map(_subgroup_of)
    return out


def topic_leaders(raw: pd.DataFrame, ident: Identities, top_n: int = 3, named: bool = True) -> pd.DataFrame:
    """Return top human leaders per topic from CSV rows, merging aliases and excluding bots/outside."""
    t = raw[raw["context"].str.startswith("topic:")].copy()
    if t.empty:
        return pd.DataFrame(columns=["topic"] + [f"#{i}" for i in range(1, top_n + 1)])
    resolved = [ident.classify(u, n) for u, n in zip(t["username"], t["name"])]
    t["kind"] = [k for k, _ in resolved]
    t["person"] = [p for _, p in resolved]
    t = t[t["kind"].isin(["person", "unmapped"])].copy()
    if t.empty:
        return pd.DataFrame(columns=["topic"] + [f"#{i}" for i in range(1, top_n + 1)])
    t["topic"] = t["context"].str.removeprefix("topic:")

    # Merge alias shares & scores within each topic and re-rank cleanly
    merged = (
        t.groupby(["topic", "person"], as_index=False)
        .agg(score=("score", "sum"), share_pct=("share_pct", "sum"))
        .sort_values(["topic", "score"], ascending=[True, False])
    )
    merged["rank"] = merged.groupby("topic").cumcount() + 1
    merged = merged[merged["rank"] <= top_n].copy()

    if named:
        merged["label"] = merged["person"] + " (" + merged["share_pct"].round(1).astype(str) + "%)"
    else:
        merged["label"] = "Leader #" + merged["rank"].astype(str) + " (" + merged["share_pct"].round(1).astype(str) + "%)"
    piv = merged.pivot(index="topic", columns="rank", values="label").rename(columns=lambda r: f"#{r}").reset_index()
    return piv


@dataclass
class SmeSummary:
    scorecard: pd.DataFrame
    projects: pd.DataFrame
    metrics: dict
    lists: dict  # named lists behind the findings
    monthly_activity: pd.DataFrame = field(default_factory=pd.DataFrame)
    topic_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    skill_matrix: pd.DataFrame = field(default_factory=pd.DataFrame)
    skill_clusters: pd.DataFrame = field(default_factory=pd.DataFrame)
    lorenz: pd.DataFrame = field(default_factory=pd.DataFrame)


def summarize(raw: pd.DataFrame, ident: Identities) -> SmeSummary:
    """Summarize from `sme_report.csv` (legacy Top-5 mode; reproduces 2026-11-15 baseline)."""
    rows = parse_rows(raw, ident)
    sc = scorecard(rows)
    pt = project_table(rows)
    bot_comments = float(rows.loc[rows.kind == "bot", "comments"].sum())

    people_comments = float(sc.review_comments.sum()) if len(sc) else 0.0
    approvals_sum = float(sc.approvals.sum()) if len(sc) else 0.0
    top2 = float(sc.review_comments.nlargest(2).sum()) if len(sc) else 0.0
    single = pt[pt.owner_share >= SINGLE_OWNER_SHARE].sort_values("owner_share", ascending=False)
    bf1 = pt[pt.bus_factor == 1].sort_values("owner_share", ascending=False) if "bus_factor" in pt else single
    active_single = single[single.last_active_days.fillna(9999) <= STALE_DAYS]
    no_appr = pt[(pt.mrs > 0) & (pt.approvals == 0)]
    with_activity = pt[pt.last_active_days.notna()]
    stale = with_activity[with_activity.last_active_days > STALE_DAYS]
    no_comment = sc[(sc.approvals >= NO_COMMENT_MIN_APPROVALS) & (sc.review_comments == 0)]
    heavy = sc[(sc.mrs >= HEAVY_SHIPPER_MIN_MRS) & (sc.approvals_per_mr < HEAVY_SHIPPER_MAX_APPROVALS_PER_MR)]
    inactive = sc[sc.last_active_days > INACTIVE_PERSON_DAYS]
    large = sc[(sc.commits_per_mr >= LARGE_MR_COMMITS) & (sc.mrs >= LARGE_MR_MIN_MRS)]
    owner_counts = single.owner.value_counts()
    unmapped_df = rows[rows.kind == "unmapped"][["username", "name", "project"]].copy()

    metrics = {
        "source_mode": "csv",
        "people": len(sc), "projects": len(pt),
        "mrs_merged": float(sc.mrs.sum()), "approvals": approvals_sum,
        "review_comments": people_comments, "bot_comments": bot_comments,
        "comments_per_100_approvals": float(100 * people_comments / approvals_sum) if approvals_sum else 0.0,
        "top2_comment_share": float(100 * top2 / people_comments) if people_comments else 0.0,
        "single_owner_projects": len(single),
        "active_single_owner_projects": len(active_single),
        "bus_factor_1_projects": len(bf1),
        "top_owner_projects": int(owner_counts.iloc[0]) if len(owner_counts) else 0,
        "no_approval_projects": len(no_appr),
        "stale_projects": len(stale), "projects_with_activity": len(with_activity),
        "no_comment_approvers": len(no_comment), "heavy_shippers": len(heavy),
        "inactive_people": len(inactive), "large_mr_people": len(large),
        "unmapped_identities": int((rows.kind == "unmapped").sum()),
        "unmapped_accounts": int(unmapped_df["username"].nunique()) if not unmapped_df.empty else 0,
        "review_gini": round(gini_coefficient(sc["approvals"]) if len(sc) else 0.0, 3),
        "mr_gini": round(gini_coefficient(sc["mrs"]) if len(sc) else 0.0, 3),
    }
    lists = {
        "single_owner": single, "active_single_owner": active_single, "bus_factor_1": bf1,
        "no_approval": no_appr, "stale": stale,
        "no_comment": no_comment, "heavy_shippers": heavy, "inactive": inactive, "large_mr": large,
        "owner_counts": owner_counts,
        "top_commenters": sc.nlargest(2, "review_comments"),
        "unmapped": unmapped_df,
    }
    return SmeSummary(sc, pt, metrics, lists, lorenz=lorenz_curve(sc))


def _parse_iso_utc(val: object) -> datetime:
    s = str(val or "").strip()
    if not s:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _build_skills(person_topic_scores: dict[str, dict[str, float]], n_clusters: int = 4) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build contributor x skill-domain matrix and K-Means skill archetypes."""
    rows: dict[str, dict[str, float]] = {}
    for person, tmap in person_topic_scores.items():
        skill_scores: dict[str, float] = {}
        for skill, topic_keys in SKILL_TAXONOMY.items():
            val = sum(v for t, v in tmap.items() if t in topic_keys)
            skill_scores[skill] = round(val, 2)
        if sum(skill_scores.values()) > 0:
            rows[person] = skill_scores

    if not rows:
        empty = pd.DataFrame(columns=["person", *SKILL_TAXONOMY.keys()])
        return empty, empty.assign(cluster=[], archetype=[])

    mat = pd.DataFrame.from_dict(rows, orient="index").fillna(0.0)
    mat = mat.reindex(sorted(SKILL_TAXONOMY.keys()), axis=1)
    mat.index.name = "person"

    normed = normalize(mat.to_numpy(dtype=float), norm="l2")
    distinct_points = len(np.unique(np.round(normed, 6), axis=0))
    k = min(n_clusters, len(mat), distinct_points)
    clusters_df = mat.copy()
    if k >= 2:
        km = KMeans(n_clusters=k, n_init=10, random_state=42)
        labels = km.fit_predict(normed)
        clusters_df["cluster"] = labels
        # Name each cluster after its top-2 centroid skills
        archetypes: dict[int, str] = {}
        cols = list(mat.columns)
        for cid in range(k):
            center = km.cluster_centers_[cid]
            top_idx = np.argsort(center)[::-1][:2]
            top_names = [cols[idx] for idx in top_idx if center[idx] > 0.05]
            archetypes[cid] = " + ".join(top_names) if top_names else f"Cluster {cid + 1}"
        clusters_df["archetype"] = [archetypes[c] for c in labels]
    else:
        clusters_df["cluster"] = 0
        clusters_df["archetype"] = "Generalist"

    return mat.reset_index(), clusters_df.reset_index()


def summarize_cache(
    cache_data: dict,
    ident: Identities,
    target_month: str | None = None,
    half_life_days: float = 180.0,
) -> SmeSummary:
    """Full untruncated SME analysis directly from `sme_cache.json`."""
    ref_now = _parse_iso_utc(cache_data.get("generated_at"))
    eff_month = target_month or ref_now.strftime("%Y-%m")
    projects_meta: dict[str, dict] = cache_data.get("projects") or {}
    contribs_raw: list[dict] = cache_data.get("contributions") or []

    # Deduplicate multiple CODEOWNERS rules per (raw_person_resolved, project)
    deduped_codeowners: dict[tuple[str, str], dict] = {}
    filtered_signals: list[tuple[str, str, str, dict]] = []  # (kind_class, canonical_person, raw_username, item)
    unmapped_records: list[dict] = []
    bot_comments = 0.0

    for item in contribs_raw:
        sig_kind = item.get("kind", "")
        if sig_kind == "codeowner_group":
            continue
        raw_user = str(item.get("person", ""))
        raw_disp = str(item.get("display_name") or raw_user)
        id_kind, person = ident.classify(raw_user, raw_disp)

        if id_kind == "bot":
            if sig_kind == "mr_comment":
                bot_comments += 1.0
            continue
        if id_kind == "outside":
            continue
        if id_kind == "unmapped":
            unmapped_records.append({
                "username": raw_user,
                "name": raw_disp,
                "project": str(item.get("project", "")),
                "signals": 1,
            })

        if sig_kind == "codeowner":
            key = (person, str(item.get("project", "")))
            existing = deduped_codeowners.get(key)
            if existing is None:
                merged_item = dict(item)
                merged_item["topics"] = list(item.get("topics") or [])
                deduped_codeowners[key] = (id_kind, person, raw_user, merged_item)
            else:
                prev_topics = set(existing[3].get("topics") or [])
                prev_topics.update(item.get("topics") or [])
                existing[3]["topics"] = sorted(prev_topics)
            continue

        filtered_signals.append((id_kind, person, raw_user, item))

    filtered_signals.extend(deduped_codeowners.values())

    # Per-person, per-(project, person), per-(topic, person), and per-month accumulators
    p_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    p_projects: dict[str, set[str]] = defaultdict(set)
    p_months: dict[str, set[str]] = defaultdict(set)
    p_last_ts: dict[str, datetime] = {}
    p_base_score: dict[str, float] = defaultdict(float)
    p_topic_scores: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    proj_person_score: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    proj_person_months: dict[tuple[str, str], set[str]] = defaultdict(set)
    proj_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    proj_people: dict[str, set[str]] = defaultdict(set)
    proj_last_ts: dict[str, datetime] = {}

    topic_person_score: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    monthly_buckets: dict[str, dict[str, object]] = defaultdict(
        lambda: {"mrs_merged": 0, "commits": 0, "approvals": 0, "review_comments": 0, "people": set(), "projects": set()}
    )

    for _id_kind, person, _raw_u, item in filtered_signals:
        sig_kind = item.get("kind", "")
        proj = str(item.get("project", ""))
        ts = _parse_iso_utc(item.get("timestamp"))
        topics = [str(t).lower() for t in (item.get("topics") or [])]
        w_units = float(item.get("weight_units") or 1.0)

        base = DEFAULT_WEIGHTS.get(sig_kind, 0.0)
        if sig_kind == "commit":
            base += DEFAULT_WEIGHTS["commit_lines"] * w_units
        if sig_kind == "codeowner":
            decay = 1.0
        else:
            age_days = max((ref_now - ts).total_seconds() / 86400.0, 0.0)
            decay = 0.5 ** (age_days / half_life_days)
        val = base * decay

        p_base_score[person] += val
        p_counts[person][sig_kind] += 1
        p_projects[person].add(proj)
        proj_person_score[proj][person] += val
        proj_counts[proj][sig_kind] += 1
        proj_people[proj].add(person)

        if sig_kind != "codeowner":
            ym = ts.strftime("%Y-%m")
            p_months[person].add(ym)
            proj_person_months[(proj, person)].add(ym)
            if person not in p_last_ts or ts > p_last_ts[person]:
                p_last_ts[person] = ts
            if proj not in proj_last_ts or ts > proj_last_ts[proj]:
                proj_last_ts[proj] = ts

            mb = monthly_buckets[ym]
            if sig_kind == "mr_merged":
                mb["mrs_merged"] = int(mb["mrs_merged"]) + 1
            elif sig_kind == "commit":
                mb["commits"] = int(mb["commits"]) + 1
            elif sig_kind == "mr_review":
                mb["approvals"] = int(mb["approvals"]) + 1
            elif sig_kind == "mr_comment":
                mb["review_comments"] = int(mb["review_comments"]) + 1
            mb["people"].add(person)  # type: ignore[attr-defined]
            mb["projects"].add(proj)  # type: ignore[attr-defined]

        for t in topics:
            if not t.startswith(("owns:", "dir:", "pe:")):
                p_topic_scores[person][t] += val
                topic_person_score[t][person] += val

    # Apply consistency bonus per (project, person) so rank1_projects and owner_share match SMEScorer
    rank1_by_person: dict[str, int] = defaultdict(int)
    all_projects = sorted(set(projects_meta.keys()) | set(proj_person_score.keys()))
    project_rows: list[dict] = []

    for proj in all_projects:
        pmap = proj_person_score.get(proj, {})
        boosted = {
            p: sc_val * (1.0 + min(len(proj_person_months.get((proj, p), ())), 12) / 48.0)
            for p, sc_val in pmap.items()
            if sc_val >= 0.5
        }
        ranked = sorted(boosted.items(), key=lambda kv: kv[1], reverse=True)
        total_proj_score = sum(v for _, v in ranked)
        owner = ranked[0][0] if ranked else None
        owner_share = round(100.0 * ranked[0][1] / total_proj_score, 1) if ranked and total_proj_score > 0 else None
        second_owner = ranked[1][0] if len(ranked) > 1 else None
        second_share = round(100.0 * ranked[1][1] / total_proj_score, 1) if len(ranked) > 1 and total_proj_score > 0 else 0.0
        if owner:
            rank1_by_person[owner] += 1

        # CHAOSS bus factor (50% threshold)
        bf = 0
        if ranked and total_proj_score > 0:
            acc = 0.0
            for idx, (_, sv) in enumerate(ranked, 1):
                acc += sv
                if acc / total_proj_score >= BUS_FACTOR_SHARE:
                    bf = idx
                    break
            if bf == 0:
                bf = len(ranked)

        last_ts = proj_last_ts.get(proj)
        last_days = round(max((ref_now - last_ts).total_seconds() / 86400.0, 0.0), 1) if last_ts else None
        cnt = proj_counts.get(proj, {})
        meta = projects_meta.get(proj) or {}
        project_rows.append({
            "project": proj,
            "short": proj.removeprefix("audacy-inc/devops/"),
            "subgroup": _subgroup_of(proj),
            "web_url": meta.get("web_url") or f"https://gitlab.com/{proj}",
            "mrs": float(cnt.get("mr_merged", 0)),
            "commits": float(cnt.get("commit", 0)),
            "approvals": float(cnt.get("mr_review", 0)),
            "review_comments": float(cnt.get("mr_comment", 0)),
            "contributors": len(proj_people.get(proj, ())),
            "owner": owner,
            "owner_share": owner_share,
            "second_owner": second_owner,
            "second_share": second_share,
            "bus_factor": bf,
            "last_active_days": last_days,
        })

    pt = pd.DataFrame(project_rows) if project_rows else pd.DataFrame(columns=[
        "project", "short", "subgroup", "web_url", "mrs", "commits", "approvals",
        "review_comments", "contributors", "owner", "owner_share", "second_owner",
        "second_share", "bus_factor", "last_active_days",
    ])

    # Build person scorecard
    sc_rows: list[dict] = []
    for person, base_sc in p_base_score.items():
        months_n = len(p_months[person])
        final_sc = base_sc * (1.0 + min(months_n, 12) / 48.0)
        if final_sc < 0.5:
            continue
        cnt = p_counts[person]
        mrs_n = float(cnt.get("mr_merged", 0))
        commits_n = float(cnt.get("commit", 0))
        appr_n = float(cnt.get("mr_review", 0))
        comm_n = float(cnt.get("mr_comment", 0))
        issues_n = float(cnt.get("issue_closed", 0))
        co_n = int(cnt.get("codeowner", 0))
        last_ts = p_last_ts.get(person)
        last_days = round(max((ref_now - last_ts).total_seconds() / 86400.0, 0.0), 1) if last_ts else None

        sc_rows.append({
            "person": person,
            "projects": len(p_projects[person]),
            "mrs": mrs_n,
            "commits": commits_n,
            "approvals": appr_n,
            "review_comments": comm_n,
            "issues_closed": issues_n,
            "codeowner_projects": co_n,
            "score": round(final_sc, 1),
            "last_active_days": last_days,
            "months_active": months_n,
            "rank1_projects": rank1_by_person.get(person, 0),
            "approvals_per_mr": (appr_n / mrs_n) if mrs_n > 0 else np.nan,
            "comments_per_approval": (comm_n / appr_n) if appr_n > 0 else np.nan,
            "commits_per_mr": (commits_n / mrs_n) if mrs_n > 0 else np.nan,
        })

    sc = pd.DataFrame(sc_rows).sort_values("score", ascending=False).reset_index(drop=True) if sc_rows else pd.DataFrame(columns=[
        "person", "projects", "mrs", "commits", "approvals", "review_comments",
        "issues_closed", "codeowner_projects", "score", "last_active_days",
        "months_active", "rank1_projects", "approvals_per_mr", "comments_per_approval", "commits_per_mr",
    ])

    # Build topic summary table (top 15 topics with bus factor & Named/Team labels)
    topic_rows: list[dict] = []
    sorted_topics = sorted(topic_person_score.items(), key=lambda kv: sum(kv[1].values()), reverse=True)[:20]
    for topic, pmap in sorted_topics:
        ranked_t = sorted(
            ((p, v * (1.0 + min(len(p_months[p]), 12) / 48.0)) for p, v in pmap.items() if v >= 0.5),
            key=lambda kv: kv[1],
            reverse=True,
        )
        tot_t = sum(v for _, v in ranked_t)
        if tot_t <= 0:
            continue
        acc = 0.0
        bf_t = len(ranked_t)
        for idx, (_, sv) in enumerate(ranked_t, 1):
            acc += sv
            if acc / tot_t >= BUS_FACTOR_SHARE:
                bf_t = idx
                break
        row_t: dict[str, object] = {
            "topic": topic,
            "contributors": len(ranked_t),
            "bus_factor": bf_t,
            "total_score": round(tot_t, 1),
        }
        for rank_idx in range(1, 4):
            if len(ranked_t) >= rank_idx:
                p_name, p_val = ranked_t[rank_idx - 1]
                pct = round(100.0 * p_val / tot_t, 1)
                row_t[f"#{rank_idx}"] = f"{p_name} ({pct}%)"
                row_t[f"team_#{rank_idx}"] = f"Leader #{rank_idx} ({pct}%)"
            else:
                row_t[f"#{rank_idx}"] = "–"
                row_t[f"team_#{rank_idx}"] = "–"
        topic_rows.append(row_t)
    topic_df = pd.DataFrame(topic_rows)

    # Monthly activity series (last 12 months up to eff_month)
    ma_rows = []
    for ym in sorted(monthly_buckets):
        if ym > eff_month:
            continue
        b = monthly_buckets[ym]
        ap_m = int(b["approvals"])  # type: ignore[arg-type]
        cm_m = int(b["review_comments"])  # type: ignore[arg-type]
        ma_rows.append({
            "month": ym,
            "mrs_merged": int(b["mrs_merged"]),  # type: ignore[arg-type]
            "commits": int(b["commits"]),  # type: ignore[arg-type]
            "approvals": ap_m,
            "review_comments": cm_m,
            "active_people": len(b["people"]),  # type: ignore[arg-type]
            "active_projects": len(b["projects"]),  # type: ignore[arg-type]
            "comments_per_100_approvals": round(100.0 * cm_m / ap_m, 1) if ap_m else 0.0,
        })
    monthly_df = pd.DataFrame(ma_rows).tail(12).reset_index(drop=True) if ma_rows else pd.DataFrame(
        columns=["month", "mrs_merged", "commits", "approvals", "review_comments", "active_people", "active_projects", "comments_per_100_approvals"]
    )

    skill_mat, skill_clust = _build_skills(p_topic_scores)

    # Lists & KPI metrics
    people_comments = float(sc.review_comments.sum()) if len(sc) else 0.0
    approvals_sum = float(sc.approvals.sum()) if len(sc) else 0.0
    top2 = float(sc.review_comments.nlargest(2).sum()) if len(sc) else 0.0

    single = pt[pt.owner_share.fillna(0) >= SINGLE_OWNER_SHARE].sort_values("owner_share", ascending=False)
    active_single = single[single.last_active_days.fillna(9999) <= STALE_DAYS]
    bf1 = pt[pt.bus_factor == 1].sort_values("owner_share", ascending=False)
    no_appr = pt[(pt.mrs > 0) & (pt.approvals == 0)].sort_values("mrs", ascending=False)
    with_activity = pt[pt.last_active_days.notna()]
    stale = with_activity[with_activity.last_active_days > STALE_DAYS]

    no_comment = sc[(sc.approvals >= NO_COMMENT_MIN_APPROVALS) & (sc.review_comments == 0)]
    heavy = sc[(sc.mrs >= HEAVY_SHIPPER_MIN_MRS) & (sc.approvals_per_mr.fillna(0) < HEAVY_SHIPPER_MAX_APPROVALS_PER_MR)]
    inactive = sc[sc.last_active_days.fillna(0) > INACTIVE_PERSON_DAYS]
    large = sc[(sc.commits_per_mr.fillna(0) >= LARGE_MR_COMMITS) & (sc.mrs >= LARGE_MR_MIN_MRS)]
    owner_counts = single.owner.value_counts()

    unmapped_df = pd.DataFrame(unmapped_records) if unmapped_records else pd.DataFrame(columns=["username", "name", "project", "signals"])

    # Current-month cohort flow values
    cur_m = monthly_df[monthly_df["month"] == eff_month]
    if cur_m.empty and not monthly_df.empty:
        cur_m = monthly_df.tail(1)
    m_mrs = float(cur_m["mrs_merged"].iloc[0]) if not cur_m.empty else 0.0
    m_appr = float(cur_m["approvals"].iloc[0]) if not cur_m.empty else 0.0
    m_comm = float(cur_m["review_comments"].iloc[0]) if not cur_m.empty else 0.0
    m_peop = int(cur_m["active_people"].iloc[0]) if not cur_m.empty else 0
    m_c100 = float(cur_m["comments_per_100_approvals"].iloc[0]) if not cur_m.empty else 0.0

    metrics = {
        "source_mode": "cache",
        "people": len(sc),
        "projects": len(pt),
        "mrs_merged": float(sc.mrs.sum()) if len(sc) else 0.0,
        "approvals": approvals_sum,
        "review_comments": people_comments,
        "bot_comments": bot_comments,
        "comments_per_100_approvals": float(100 * people_comments / approvals_sum) if approvals_sum else 0.0,
        "top2_comment_share": float(100 * top2 / people_comments) if people_comments else 0.0,
        "single_owner_projects": len(single),
        "active_single_owner_projects": len(active_single),
        "bus_factor_1_projects": len(bf1),
        "top_owner_projects": int(owner_counts.iloc[0]) if len(owner_counts) else 0,
        "no_approval_projects": len(no_appr),
        "stale_projects": len(stale),
        "projects_with_activity": len(with_activity),
        "no_comment_approvers": len(no_comment),
        "heavy_shippers": len(heavy),
        "inactive_people": len(inactive),
        "large_mr_people": len(large),
        "unmapped_identities": len(unmapped_df),
        "unmapped_accounts": int(unmapped_df["username"].nunique()) if not unmapped_df.empty else 0,
        "review_gini": round(gini_coefficient(sc["approvals"]) if len(sc) else 0.0, 3),
        "mr_gini": round(gini_coefficient(sc["mrs"]) if len(sc) else 0.0, 3),
        # Monthly cohort flow metrics
        "month_mrs_merged": m_mrs,
        "month_approvals": m_appr,
        "month_review_comments": m_comm,
        "month_active_people": m_peop,
        "month_comments_per_100_approvals": m_c100,
    }
    lists = {
        "single_owner": single,
        "active_single_owner": active_single,
        "bus_factor_1": bf1,
        "no_approval": no_appr,
        "stale": stale,
        "no_comment": no_comment,
        "heavy_shippers": heavy,
        "inactive": inactive,
        "large_mr": large,
        "owner_counts": owner_counts,
        "top_commenters": sc.nlargest(2, "review_comments") if len(sc) else sc,
        "unmapped": unmapped_df,
    }
    return SmeSummary(
        scorecard=sc,
        projects=pt,
        metrics=metrics,
        lists=lists,
        monthly_activity=monthly_df,
        topic_summary=topic_df,
        skill_matrix=skill_mat,
        skill_clusters=skill_clust,
        lorenz=lorenz_curve(sc),
    )
