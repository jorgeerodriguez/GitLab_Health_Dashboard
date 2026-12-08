"""GCP IAM-change analysis over the CSVs written by GitLab_IAM_Report.py."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .identities import Identities

UNPARSED_ROLES = frozenset({"(outside diff context)", "(not in diff)", ""})
MEMBER_TYPE_LABELS = {
    "service_account": "Service Account",
    "group": "Google Group",
    "workload_identity": "Workload Identity",
    "google_service_agent": "Google Service Agent",
    "user": "Individual User",
    "terraform_reference": "Terraform Reference",
    "domain": "Domain",
    "unknown": "Unresolved in Diff",
}


@dataclass
class IamSummary:
    mrs: pd.DataFrame
    grants: pd.DataFrame
    metrics: dict
    monthly: pd.DataFrame   # MRs created per month (with lead time & prod self-merge stats)
    as_of: str
    monthly_grants: pd.DataFrame = field(default_factory=pd.DataFrame)
    sankey: pd.DataFrame = field(default_factory=pd.DataFrame)
    self_service_candidates: pd.DataFrame = field(default_factory=pd.DataFrame)


def summarize(
    mrs: pd.DataFrame,
    grants: pd.DataFrame,
    target_month: str | None = None,
    ident: Identities | None = None,
) -> IamSummary:
    mrs = mrs.copy()
    grants = grants.copy()

    mrs["created_dt"] = pd.to_datetime(mrs["created_at"], utc=True, errors="coerce")
    mrs["merged_dt"] = pd.to_datetime(mrs.get("merged_at"), utc=True, errors="coerce")
    mrs["month"] = mrs["created_dt"].dt.strftime("%Y-%m")

    grants["created_dt"] = pd.to_datetime(grants["created_at"], utc=True, errors="coerce")
    grants["month"] = grants["created_dt"].dt.strftime("%Y-%m")
    grants["role"] = grants["role"].fillna("")
    grants["member"] = grants["member"].fillna("")
    grants["member_type"] = grants["member_type"].fillna("unknown")
    grants["risk_tier"] = grants["risk_tier"].fillna("unknown")

    if ident is not None:
        mrs["author_person"] = [ident.classify(a, a)[1] if pd.notna(a) and str(a) else "" for a in mrs["author"]]
        mrs["merged_by_person"] = [ident.classify(m, m)[1] if pd.notna(m) and str(m) else "" for m in mrs["merged_by"]]
    else:
        mrs["author_person"] = mrs["author"].fillna("")
        mrs["merged_by_person"] = mrs["merged_by"].fillna("")

    max_dt = mrs["created_dt"].max()
    as_of = max_dt.strftime("%Y-%m-%d") if pd.notna(max_dt) else (target_month or "")
    eff_month = target_month or (as_of[:7] if len(as_of) >= 7 else "")

    # Monthly MR breakdown
    mrs["is_merged"] = mrs["state"] == "merged"
    mrs["is_prod_merged"] = mrs["is_merged"] & (mrs["env"] == "prod")
    mrs["is_prod_self_merged"] = mrs["is_prod_merged"] & (mrs["author"] == mrs["merged_by"])

    monthly = (
        mrs.groupby("month", as_index=False)
        .agg(
            mrs=("iid", "size"),
            merged_mrs=("is_merged", "sum"),
            prod_mrs=("is_prod_merged", "sum"),
            prod_self_merged=("is_prod_self_merged", "sum"),
            median_lead_hours=("lead_time_hours", "median"),
            p90_lead_hours=("lead_time_hours", lambda s: float(s.dropna().quantile(0.9)) if s.notna().any() else 0.0),
        )
        .sort_values("month")
        .reset_index(drop=True)
    )

    # Monthly grants added/removed/net & risk tiers
    if not grants.empty and grants["month"].notna().any():
        g_added = grants[grants["action"] == "added"]
        g_removed = grants[grants["action"] == "removed"]
        mg = pd.DataFrame({"month": sorted(grants["month"].dropna().unique())})
        mg["added"] = mg["month"].map(g_added.groupby("month").size()).fillna(0).astype(int)
        mg["removed"] = mg["month"].map(g_removed.groupby("month").size()).fillna(0).astype(int)
        mg["net"] = mg["added"] - mg["removed"]
        for tier in ("high", "medium", "low", "unknown"):
            sub = g_added[g_added["risk_tier"] == tier]
            mg[f"{tier}_added"] = mg["month"].map(sub.groupby("month").size()).fillna(0).astype(int)
    else:
        mg = pd.DataFrame(columns=["month", "added", "removed", "net", "high_added", "medium_added", "low_added", "unknown_added"])

    merged = mrs[mrs.state == "merged"]
    prod = merged[merged.env == "prod"]
    self_merged = int((prod.author == prod.merged_by).sum())
    added = grants[grants.action == "added"]
    role = added.role.fillna("")

    full = monthly[monthly.month < as_of[:7]] if as_of else monthly
    peak = full.loc[full.mrs.idxmax()] if len(full) else (monthly.iloc[0] if len(monthly) else pd.Series({"month": "", "mrs": 0}))
    last_full = full.iloc[-1] if len(full) else (monthly.iloc[-1] if len(monthly) else pd.Series({"month": "", "mrs": 0}))

    # Sankey flow: Principal Type -> Risk Tier -> Environment
    readable_added = added[~added["role"].isin(UNPARSED_ROLES)].copy()
    if not readable_added.empty:
        readable_added["principal_label"] = readable_added["member_type"].map(lambda k: MEMBER_TYPE_LABELS.get(k, k))
        readable_added["risk_label"] = readable_added["risk_tier"].str.capitalize() + " Risk"
        readable_added["env_label"] = readable_added["env"].fillna("n/a").str.upper()
        sankey = (
            readable_added.groupby(["principal_label", "risk_label", "env_label"], as_index=False)
            .size()
            .rename(columns={"size": "grants"})
            .sort_values("grants", ascending=False)
        )
    else:
        sankey = pd.DataFrame(columns=["principal_label", "risk_label", "env_label", "grants"])

    # Self-service automation candidates
    clean_added = added[(~added["role"].isin(UNPARSED_ROLES)) & (added["member_type"] != "unknown")]
    if not clean_added.empty:
        candidates = (
            clean_added.groupby(["role", "member_type"], as_index=False)
            .agg(
                grants=("role", "size"),
                mrs=("url", "nunique"),
                repos=("repo", "nunique"),
                risk_tier=("risk_tier", "first"),
            )
            .sort_values("grants", ascending=False)
        )
        candidates["auto_merge_ready"] = (
            candidates["risk_tier"].isin(["low", "medium"])
            & candidates["member_type"].isin(["service_account", "group", "workload_identity"])
        )
    else:
        candidates = pd.DataFrame(columns=["role", "member_type", "grants", "mrs", "repos", "risk_tier", "auto_merge_ready"])

    # Cohort flow for target_month (falls back to latest available month in snapshot)
    m_mrs_df = mrs[mrs["month"] == eff_month]
    if m_mrs_df.empty and not monthly.empty:
        eff_month = str(monthly["month"].iloc[-1])
        m_mrs_df = mrs[mrs["month"] == eff_month]
    m_grants_df = grants[grants["month"] == eff_month]
    m_added_df = m_grants_df[m_grants_df["action"] == "added"]
    m_removed_df = m_grants_df[m_grants_df["action"] == "removed"]
    m_merged_df = m_mrs_df[m_mrs_df["state"] == "merged"]
    m_prod_df = m_merged_df[m_merged_df["env"] == "prod"]
    m_prod_self = int((m_prod_df["author"] == m_prod_df["merged_by"]).sum())

    unresolved_mask = grants["role"].isin(UNPARSED_ROLES) | (grants["member_type"] == "unknown") | grants["member"].str.startswith("(")
    unresolved_rate = 100.0 * float(unresolved_mask.mean()) if len(grants) else 0.0

    metrics = {
        "iam_mrs": len(mrs),
        "iam_grants": len(grants),
        "repos": int(mrs.repo.nunique()) if len(mrs) else 0,
        "prod_merged": len(prod),
        "prod_self_merged": self_merged,
        "prod_self_merge_rate": 100 * self_merged / len(prod) if len(prod) else 0.0,
        "prod_p90_hours": float(prod.lead_time_hours.quantile(0.9)) if len(prod) and prod.lead_time_hours.notna().any() else 0.0,
        "all_p90_hours": float(merged.lead_time_hours.quantile(0.9)) if len(merged) and merged.lead_time_hours.notna().any() else 0.0,
        "closed_unmerged_rate": 100 * float((mrs.state == "closed").mean()) if len(mrs) else 0.0,
        "no_jira_rate": 100 * float((mrs.jira_key.isna() | (mrs.jira_key == "")).mean()) if len(mrs) else 0.0,
        "user_grants_added": int((added.member_type == "user").sum()),
        "high_risk_grants_added": int((added.risk_tier == "high").sum()),
        "group_sa_user_grants": int(((role == "roles/iam.serviceAccountUser") & (added.member_type == "group")).sum()),
        "group_secretmanager_admin": int((role.str.contains("secretmanager.admin") & (added.member_type == "group")).sum()),
        "peak_month": str(peak.month),
        "peak_month_mrs": int(peak.mrs),
        "last_full_month": str(last_full.month),
        "last_full_month_mrs": int(last_full.mrs),
        "first_month_mrs": int(monthly.iloc[0].mrs) if len(monthly) else 0,
        "unresolved_grant_rate": unresolved_rate,
        # Monthly cohort flow metrics (strictly within eff_month)
        "cohort_month": eff_month,
        "month_iam_mrs": len(m_mrs_df),
        "month_grants_added": len(m_added_df),
        "month_grants_removed": len(m_removed_df),
        "month_net_grants": len(m_added_df) - len(m_removed_df),
        "month_high_risk_added": int((m_added_df["risk_tier"] == "high").sum()),
        "month_prod_merged": len(m_prod_df),
        "month_prod_self_merge_rate": 100.0 * m_prod_self / len(m_prod_df) if len(m_prod_df) else 0.0,
        "month_prod_p90_hours": float(m_prod_df.lead_time_hours.quantile(0.9)) if len(m_prod_df) and m_prod_df.lead_time_hours.notna().any() else 0.0,
        "month_user_grants_added": int((m_added_df["member_type"] == "user").sum()),
        "month_no_jira_rate": 100.0 * float((m_mrs_df.jira_key.isna() | (m_mrs_df.jira_key == "")).mean()) if len(m_mrs_df) else 0.0,
    }
    return IamSummary(
        mrs=mrs,
        grants=grants,
        metrics=metrics,
        monthly=monthly,
        as_of=as_of,
        monthly_grants=mg,
        sankey=sankey,
        self_service_candidates=candidates,
    )
