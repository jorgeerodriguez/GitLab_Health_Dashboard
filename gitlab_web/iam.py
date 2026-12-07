"""GCP IAM-change analysis over the CSVs written by GitLab_IAM_Report.py."""

from dataclasses import dataclass

import pandas as pd


@dataclass
class IamSummary:
    mrs: pd.DataFrame
    grants: pd.DataFrame
    metrics: dict
    monthly: pd.DataFrame   # MRs created per month (the last month may be partial)
    as_of: str


def summarize(mrs: pd.DataFrame, grants: pd.DataFrame) -> IamSummary:
    mrs = mrs.copy()
    mrs["month"] = pd.to_datetime(mrs["created_at"]).dt.strftime("%Y-%m")
    as_of = pd.to_datetime(mrs["created_at"]).max().strftime("%Y-%m-%d")
    monthly = mrs.groupby("month").size().rename("mrs").reset_index()

    merged = mrs[mrs.state == "merged"]
    prod = merged[merged.env == "prod"]
    self_merged = int((prod.author == prod.merged_by).sum())
    added = grants[grants.action == "added"]
    role = added.role.fillna("")

    full = monthly[monthly.month < as_of[:7]]   # drop the month still in progress
    peak = full.loc[full.mrs.idxmax()] if len(full) else monthly.iloc[0]
    last_full = full.iloc[-1] if len(full) else monthly.iloc[-1]

    metrics = {
        "iam_mrs": len(mrs), "iam_grants": len(grants), "repos": int(mrs.repo.nunique()),
        "prod_merged": len(prod), "prod_self_merged": self_merged,
        "prod_self_merge_rate": 100 * self_merged / len(prod) if len(prod) else 0.0,
        "prod_p90_hours": float(prod.lead_time_hours.quantile(0.9)) if len(prod) else 0.0,
        "all_p90_hours": float(merged.lead_time_hours.quantile(0.9)) if len(merged) else 0.0,
        "closed_unmerged_rate": 100 * float((mrs.state == "closed").mean()),
        "no_jira_rate": 100 * float(mrs.jira_key.isna().mean()),
        "user_grants_added": int(((added.member_type == "user")).sum()),
        "group_sa_user_grants": int(((role == "roles/iam.serviceAccountUser") & (added.member_type == "group")).sum()),
        "group_secretmanager_admin": int((role.str.contains("secretmanager.admin") & (added.member_type == "group")).sum()),
        "peak_month": peak.month, "peak_month_mrs": int(peak.mrs),
        "last_full_month": last_full.month, "last_full_month_mrs": int(last_full.mrs),
        "first_month_mrs": int(monthly.iloc[0].mrs),
    }
    return IamSummary(mrs, grants, metrics, monthly, as_of)
