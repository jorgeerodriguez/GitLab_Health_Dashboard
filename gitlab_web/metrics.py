"""KPIs, auto-generated findings, remediation tracking, and recommended actions for the executive report.

Every number on the executive page comes from a KPI defined here, with its
definition, sparkline history, and flow-vs-posture classification attached.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from . import iam, pulse, sa, sme, snapshots
from .identities import Identities, load_identities
from .paths import IDENTITIES_FILE, PULSE_HISTORY_DIR, REPORTS_DIR, SA_FINDINGS_CSV


@dataclass
class Kpi:
    key: str
    label: str
    value: float
    unit: str            # int | pct | hours | ratio | score
    area: str            # SME | IAM | CICD | SA
    good: str            # "down" (lower is better) | "up" | "" (neutral)
    definition: str
    previous: float | None = None
    previous_month: str | None = None
    kind: str = "posture"                                       # "flow" (within month) | "posture" (state)
    history: list[tuple[str, float]] = field(default_factory=list)  # [(period_label, value), ...]

    @property
    def delta(self) -> float | None:
        return None if self.previous is None else self.value - self.previous

    def fmt(self, v: float | None = None) -> str:
        v = self.value if v is None else v
        return {
            "int": f"{v:,.0f}",
            "pct": f"{v:.1f}%",
            "hours": f"{v:,.0f}h",
            "ratio": f"{v:.2f}",
            "score": f"{v:.2f}",
        }[self.unit]

    def fmt_delta(self) -> str | None:
        d = self.delta
        if d is None:
            return None
        return {
            "int": f"{d:+,.0f}",
            "pct": f"{d:+.1f} pts",
            "hours": f"{d:+,.0f}h",
            "ratio": f"{d:+.2f}",
            "score": f"{d:+.2f}",
        }[self.unit]

    @property
    def trend(self) -> str:
        """better | worse | flat | none, using the KPI's good direction."""
        d = self.delta
        if d is None:
            return "none"
        if abs(d) < 1e-9 or not self.good:
            return "flat"
        return "better" if (d < 0) == (self.good == "down") else "worse"


@dataclass
class Finding:
    area: str
    severity: str        # high | medium | info
    title: str
    named: str           # text for leadership, names people
    team: str            # text for the team, patterns only (zero individual names)
    action_named: str = ""
    action_team: str = ""

    def text(self, named: bool) -> str:
        return self.named if named else self.team

    def action(self, named: bool) -> str:
        return self.action_named if named else self.action_team


@dataclass
class ExecReport:
    month: str
    kpis: list[Kpi] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    sources: dict = field(default_factory=dict)          # dataset -> as_of
    previous: dict = field(default_factory=dict)         # dataset -> previous month used for deltas
    remediation: dict = field(default_factory=dict)      # Wins vs Carryover between snapshots
    subgroup: str | None = None
    sme_mode: str = "cache"
    sme: "sme.SmeSummary | None" = None
    iam: "iam.IamSummary | None" = None
    pulse: "pulse.PulseSummary | None" = None
    sa: "sa.SaSummary | None" = None


def _join(names, limit: int = 6) -> str:
    names = [str(n) for n in names if str(n).strip()]
    shown = names[:limit] + ([f"+{len(names) - limit} more"] if len(names) > limit else [])
    return ", ".join(shown)


def _ident() -> Identities:
    return load_identities(IDENTITIES_FILE)


@lru_cache(maxsize=32)
def _sme_summary_cached(month: str, mode: str, ident_mtime: float, snap_version: float) -> "sme.SmeSummary":
    ident = _ident()
    cache_path = snapshots.snapshot_dir(month) / "sme_cache.json"
    if mode == "cache" and cache_path.exists():
        import json
        return sme.summarize_cache(json.loads(cache_path.read_text(encoding="utf-8")), ident, target_month=month)
    if snapshots.has(month, "sme"):
        return sme.summarize(snapshots.read(month, "sme"), ident)
    if cache_path.exists():
        import json
        return sme.summarize_cache(json.loads(cache_path.read_text(encoding="utf-8")), ident, target_month=month)
    raise FileNotFoundError(f"No SME data found in snapshot {month}")


@lru_cache(maxsize=32)
def _iam_summary_cached(month: str, ident_mtime: float, snap_version: float) -> "iam.IamSummary":
    return iam.summarize(
        snapshots.read(month, "iam_mrs"),
        snapshots.read(month, "iam_grants"),
        target_month=month,
        ident=_ident(),
    )


@lru_cache(maxsize=32)
def _pulse_summary_cached(
    month: str,
    subgroup: str | None,
    ident_mtime: float,
    snap_version: float,
    rep_mtime: float,
) -> "pulse.PulseSummary":
    return pulse.summarize(month, ident=_ident(), subgroup=subgroup)


@lru_cache(maxsize=32)
def _sa_summary_cached(month: str, subgroup: str | None, snap_version: float, sa_mtime: float) -> "sa.SaSummary":
    return sa.summarize(month, subgroup=subgroup)


def sme_summary(month: str, mode: str = "cache") -> "sme.SmeSummary":
    mt = IDENTITIES_FILE.stat().st_mtime if IDENTITIES_FILE.exists() else 0.0
    return _sme_summary_cached(month, mode, mt, snapshots.version(month))


def iam_summary(month: str) -> "iam.IamSummary":
    mt = IDENTITIES_FILE.stat().st_mtime if IDENTITIES_FILE.exists() else 0.0
    return _iam_summary_cached(month, mt, snapshots.version(month))


def pulse_summary(month: str, subgroup: str | None = None) -> "pulse.PulseSummary":
    mt = IDENTITIES_FILE.stat().st_mtime if IDENTITIES_FILE.exists() else 0.0
    p_csv = REPORTS_DIR / "pipelines.csv"
    h_pq = PULSE_HISTORY_DIR / "pipelines.parquet"
    rep_mt = max(p_csv.stat().st_mtime if p_csv.exists() else 0.0, h_pq.stat().st_mtime if h_pq.exists() else 0.0)
    return _pulse_summary_cached(month, subgroup, mt, snapshots.version(month), rep_mt)


def sa_summary(month: str, subgroup: str | None = None) -> "sa.SaSummary":
    sa_mt = SA_FINDINGS_CSV.stat().st_mtime if SA_FINDINGS_CSV.exists() else 0.0
    return _sa_summary_cached(month, subgroup, snapshots.version(month), sa_mt)


def available_subgroups(month: str) -> list[str]:
    """Return sorted distinct subgroups seen across SME and Pulse projects."""
    subs: set[str] = set()
    if snapshots.has_sme(month):
        s = sme_summary(month)
        if "subgroup" in s.projects.columns:
            subs |= set(s.projects["subgroup"].dropna().astype(str))
    p = pulse_summary(month)
    if p.available and "subgroup" in p.pipelines.columns:
        subs |= set(p.pipelines["subgroup"].dropna().astype(str))
    subs.discard("")
    subs.discard("instance")
    return sorted(subs)


_SME_KPIS = [
    ("mrs_merged", "MRs merged (12M window)", "int", "up", "posture",
     "Human-authored merged MRs across all contributors in the 12-month window (bots & outside accounts excluded)."),
    ("comments_per_100_approvals", "Comments per 100 approvals", "ratio", "up", "posture",
     "Human review comments ÷ human approvals × 100. Measures substantive review depth vs rubber-stamping."),
    ("single_owner_projects", "Single-owner projects", "int", "down", "posture",
     f"Projects where one person holds ≥{sme.SINGLE_OWNER_SHARE:.0f}% of decayed expertise after merging aliases."),
    ("no_approval_projects", "Projects merging w/o approval", "int", "down", "posture",
     "Projects with merged MRs and zero recorded human approvals."),
    ("stale_projects", "Stale projects", "int", "down", "posture",
     f"Projects with recorded history but no activity for >{sme.STALE_DAYS} days."),
]

_IAM_KPIS = [
    ("month_iam_mrs", "IAM MRs (snapshot month)", "int", "", "flow",
     "GCP IAM merge requests opened during this snapshot month."),
    ("prod_self_merge_rate", "Prod self-merge rate", "pct", "down", "posture",
     "Share of merged prod IAM MRs where the author also merged the change."),
    ("prod_p90_hours", "Prod p90 lead time", "hours", "down", "posture",
     "90th percentile created→merged lead time for prod IAM MRs."),
    ("user_grants_added", "Direct user: grants (YTD)", "int", "down", "posture",
     "Grant additions binding an individual user: email instead of a Google group or workload identity."),
    ("no_jira_rate", "IAM MRs missing Jira key", "pct", "down", "posture",
     "Share of IAM MRs with no Jira ticket key in title or branch."),
]

_CICD_KPIS = [
    ("healthy_pct", "Healthy CI projects", "pct", "up", "posture",
     "Share of active-pipeline projects meeting the ≥70% pipeline success threshold with a passing latest run."),
    ("recent_unhealthy_projects", "Unhealthy repos (7d)", "int", "down", "flow",
     "Projects with failing or <70% pipeline health that ran within the last 7 days."),
    ("stale_mrs", "Stale open MRs (14d+)", "int", "down", "posture",
     "Non-draft open merge requests with no update in ≥14 days."),
    ("offline_runners", "Offline/stale runners", "int", "down", "posture",
     "Self-managed/on-prem runners currently offline or stale."),
    ("protection_violations", "Branch policy drift", "int", "down", "posture",
     "Projects whose default branch violates protection, force-push, or code-owner approval rules."),
]

_SA_KPIS = [
    ("critical_or_high", "Critical/High SA findings", "int", "down", "posture",
     "Committed cloud SA JSON keys, exposed access keys, or high-privilege tokens."),
    ("expiring_30d_tokens", "Tokens expiring ≤30d", "int", "down", "flow",
     "Active project/group/deploy tokens expiring within 30 days of the scan."),
    ("non_expiring_tokens", "Non-expiring tokens", "int", "down", "posture",
     "Active project/group/deploy tokens configured with no expiration date."),
    ("unmasked_ci_vars", "Unmasked credential vars", "int", "down", "posture",
     "CI/CD variables matching credential naming patterns that are not masked."),
]


def _compute_remediation(cur: "sme.SmeSummary", prev: "sme.SmeSummary | None") -> dict:
    if prev is None:
        return {}
    cur_so = set(cur.lists["single_owner"]["short"]) if not cur.lists["single_owner"].empty else set()
    prev_so = set(prev.lists["single_owner"]["short"]) if not prev.lists["single_owner"].empty else set()
    cur_na = set(cur.lists["no_approval"]["short"]) if not cur.lists["no_approval"].empty else set()
    prev_na = set(prev.lists["no_approval"]["short"]) if not prev.lists["no_approval"].empty else set()
    return {
        "resolved_single_owner": sorted(prev_so - cur_so),
        "new_single_owner": sorted(cur_so - prev_so),
        "carryover_single_owner_count": len(cur_so & prev_so),
        "resolved_no_approval": sorted(prev_na - cur_na),
        "new_no_approval": sorted(cur_na - prev_na),
        "carryover_no_approval_count": len(cur_na & prev_na),
    }


def build(month: str, sme_mode: str = "cache", subgroup: str | None = None) -> ExecReport:
    rep = ExecReport(month=month, subgroup=subgroup, sme_mode=sme_mode)
    all_months = [m for m in snapshots.list_snapshots() if m <= month]

    # 1. SME / Contributors
    if snapshots.has_sme(month):
        cur_sme = sme_summary(month, mode=sme_mode)
        prev_m = snapshots.previous_with(month, "sme_any")
        prev_sme = sme_summary(prev_m, mode=sme_mode) if prev_m else None
        rep.sme = cur_sme
        rep.remediation = _compute_remediation(cur_sme, prev_sme)

        man_ds = snapshots.manifest(month)["datasets"]
        sme_as_of = (man_ds.get("sme") or man_ds.get("sme_cache") or {}).get("as_of", "")
        rep.sources["sme"] = f"{sme_as_of} ({cur_sme.metrics.get('source_mode', sme_mode)})".strip()
        rep.previous["sme"] = prev_m

        # Build sparkline histories across snapshots (plus embedded monthly series for flow context)
        sme_snaps = [(m, sme_summary(m, mode=sme_mode)) for m in all_months if snapshots.has_sme(m)]
        for key, label, unit, good, kind, definition in _SME_KPIS:
            hist = [(m, float(s.metrics[key])) for m, s in sme_snaps if key in s.metrics]
            if key == "comments_per_100_approvals" and len(hist) < 3 and not cur_sme.monthly_activity.empty:
                hist = [
                    (str(r.month), float(r.comments_per_100_approvals))
                    for r in cur_sme.monthly_activity.tail(6).itertuples()
                ]
            rep.kpis.append(Kpi(
                key=key, label=label, value=float(cur_sme.metrics[key]), unit=unit, area="SME",
                good=good, definition=definition,
                previous=float(prev_sme.metrics[key]) if prev_sme else None,
                previous_month=prev_m, kind=kind, history=hist,
            ))
        rep.findings += _sme_findings(cur_sme, rep.remediation)

    # 2. GCP IAM
    if snapshots.has(month, "iam_mrs") and snapshots.has(month, "iam_grants"):
        cur_iam = iam_summary(month)
        prev_m = snapshots.previous_with(month, "iam_mrs")
        prev_iam = iam_summary(prev_m) if prev_m else None
        rep.iam = cur_iam
        man_iam = snapshots.manifest(month)["datasets"].get("iam_mrs", {})
        rep.sources["iam"] = man_iam.get("as_of") or cur_iam.as_of
        rep.previous["iam"] = prev_m

        iam_snaps = [(m, iam_summary(m)) for m in all_months if snapshots.has(m, "iam_mrs")]
        for key, label, unit, good, kind, definition in _IAM_KPIS:
            if key == "month_iam_mrs" and not cur_iam.monthly.empty:
                hist = [(str(r.month), float(r.mrs)) for r in cur_iam.monthly.tail(8).itertuples()]
                prev_val = float(cur_iam.monthly["mrs"].iloc[-2]) if len(cur_iam.monthly) >= 2 else (
                    float(prev_iam.metrics[key]) if prev_iam else None
                )
                prev_lbl = str(cur_iam.monthly["month"].iloc[-2]) if len(cur_iam.monthly) >= 2 else prev_m
            else:
                hist = [(m, float(s.metrics[key])) for m, s in iam_snaps if key in s.metrics]
                prev_val = float(prev_iam.metrics[key]) if prev_iam else None
                prev_lbl = prev_m
            rep.kpis.append(Kpi(
                key=key, label=label, value=float(cur_iam.metrics[key]), unit=unit, area="IAM",
                good=good, definition=definition, previous=prev_val, previous_month=prev_lbl,
                kind=kind, history=hist,
            ))
        rep.findings += _iam_findings(cur_iam)

    # 3. CI/CD & Repo Hygiene (GitLab Pulse)
    cur_pulse = pulse_summary(month, subgroup=subgroup)
    if cur_pulse.available:
        rep.pulse = cur_pulse
        suffix = "" if cur_pulse.source_kind == "snapshot" else " (latest local scan)"
        rep.sources["cicd"] = f"{cur_pulse.as_of}{suffix}"
        prev_m = snapshots.previous_with(month, "pulse_pipelines")
        prev_pulse = pulse_summary(prev_m, subgroup=subgroup) if prev_m else None
        rep.previous["cicd"] = prev_m

        tr = cur_pulse.history_trends
        trend_col_map = {
            "healthy_pct": "healthy_pct",
            " stale_mrs": "stale_mrs",
            "stale_mrs": "stale_mrs",
            "offline_runners": "offline_runners",
            "protection_violations": "protection_violations",
        }
        for key, label, unit, good, kind, definition in _CICD_KPIS:
            hist: list[tuple[str, float]] = []
            tcol = trend_col_map.get(key)
            if not tr.empty and tcol and tcol in tr.columns:
                hist = [(str(r.date_label)[:10], float(getattr(r, tcol))) for r in tr.tail(10).itertuples() if getattr(r, tcol) == getattr(r, tcol)]
                prev_val = float(tr[tcol].iloc[-2]) if len(tr) >= 2 and prev_pulse is None else (
                    float(prev_pulse.metrics[key]) if prev_pulse else None
                )
                prev_lbl = str(tr["date_label"].iloc[-2])[:10] if len(tr) >= 2 and prev_pulse is None else prev_m
            else:
                prev_val = float(prev_pulse.metrics[key]) if prev_pulse else None
                prev_lbl = prev_m
            rep.kpis.append(Kpi(
                key=key, label=label, value=float(cur_pulse.metrics[key]), unit=unit, area="CICD",
                good=good, definition=definition, previous=prev_val, previous_month=prev_lbl,
                kind=kind, history=hist,
            ))
        rep.findings += _pulse_findings(cur_pulse)

    # 4. Service Accounts & Credentials
    cur_sa = sa_summary(month, subgroup=subgroup)
    if cur_sa.available:
        rep.sa = cur_sa
        suffix = "" if cur_sa.source_kind == "snapshot" else " (latest local scan)"
        rep.sources["sa"] = f"{cur_sa.as_of}{suffix}"
        prev_m = snapshots.previous_with(month, "sa_findings")
        prev_sa = sa_summary(prev_m, subgroup=subgroup) if prev_m else None
        rep.previous["sa"] = prev_m

        sa_snaps = [(m, sa_summary(m, subgroup=subgroup)) for m in all_months if snapshots.has(m, "sa_findings")]
        for key, label, unit, good, kind, definition in _SA_KPIS:
            hist = [(m, float(s.metrics[key])) for m, s in sa_snaps if key in s.metrics]
            rep.kpis.append(Kpi(
                key=key, label=label, value=float(cur_sa.metrics[key]), unit=unit, area="SA",
                good=good, definition=definition,
                previous=float(prev_sa.metrics[key]) if prev_sa else None,
                previous_month=prev_m, kind=kind, history=hist,
            ))
        rep.findings += _sa_findings(cur_sa)

    order = {"high": 0, "medium": 1, "info": 2}
    rep.findings.sort(key=lambda f: order[f.severity])
    return rep


def _sme_findings(s: "sme.SmeSummary", remediation: dict) -> list[Finding]:
    m, L = s.metrics, s.lists
    out: list[Finding] = []

    tc = L["top_commenters"]
    tc_names = " and ".join(tc.person) if len(tc) else "top reviewers"
    out.append(Finding(
        "SME", "high" if m["comments_per_100_approvals"] < 40 else "medium", "Review depth & concentration",
        f"People left {m['review_comments']:,.0f} review comments against {m['approvals']:,.0f} approvals "
        f"({m['comments_per_100_approvals']:.0f} per 100; review Gini {m['review_gini']:.2f}). "
        f"{tc_names} wrote {m['top2_comment_share']:.0f}% of all human comments. "
        f"{m['no_comment_approvers']} people with {sme.NO_COMMENT_MIN_APPROVALS}+ approvals never commented: {_join(L['no_comment'].person)}. "
        f"Bots left {m['bot_comments']:,.0f} comments.",
        f"People left {m['review_comments']:,.0f} review comments against {m['approvals']:,.0f} approvals "
        f"({m['comments_per_100_approvals']:.0f} per 100; review Gini {m['review_gini']:.2f}). "
        f"Two contributors wrote {m['top2_comment_share']:.0f}% of them, and "
        f"{m['no_comment_approvers']} frequent approvers never left a comment. Bots left {m['bot_comments']:,.0f}.",
        "Set a norm that approvals on non-trivial MRs include substantive feedback; rebalance review load across top shippers.",
        "Agree a team norm that approvals on non-trivial MRs carry substantive review feedback and rotate review duty."))

    oc = L["owner_counts"]
    top_line = ", ".join(f"{p} ({n})" for p, n in oc.head(4).items())
    res_so = remediation.get("resolved_single_owner") or []
    res_note = f" ({len(res_so)} resolved since last snapshot: {_join(res_so, 3)})" if res_so else ""
    out.append(Finding(
        "SME", "high" if m["single_owner_projects"] >= 20 else "medium", "Key-person & bus-factor concentration",
        f"{m['single_owner_projects']} projects have one person holding ≥{sme.SINGLE_OWNER_SHARE:.0f}% of expertise "
        f"({m.get('active_single_owner_projects', m['single_owner_projects'])} active in the last {sme.STALE_DAYS}d; "
        f"CHAOSS Bus Factor = 1 on {m.get('bus_factor_1_projects', m['single_owner_projects'])} projects). "
        f"Largest holders: {top_line}.{res_note}",
        f"{m['single_owner_projects']} projects have one person holding ≥{sme.SINGLE_OWNER_SHARE:.0f}% of expertise "
        f"({m.get('active_single_owner_projects', m['single_owner_projects'])} active in the last {sme.STALE_DAYS}d; "
        f"Bus Factor = 1 on {m.get('bus_factor_1_projects', m['single_owner_projects'])} projects); "
        f"the largest single holder owns {m['top_owner_projects']} of them.{res_note}",
        "Pair secondary maintainers on active single-owner repos first, starting with repos that also merge without approval.",
        "Assign secondary maintainers to active single-owner projects, starting with repos that merge without approval."))

    if m["no_approval_projects"] > 0:
        na = L["no_approval"]
        out.append(Finding(
            "SME", "high" if m["no_approval_projects"] >= 10 else "medium", "Merges without recorded approval",
            f"{m['no_approval_projects']} projects have merged MRs and zero recorded human approvals: {_join(na.short)}.",
            f"{m['no_approval_projects']} projects have merged MRs and zero recorded human approvals: {_join(na.short)}.",
            "Require at least 1 independent MR approval on default branches for these repositories.",
            "Require at least 1 independent MR approval on default branches for these repositories."))

    if m["heavy_shippers"] > 0:
        hs = L["heavy_shippers"]
        out.append(Finding(
            "SME", "medium", "Asymmetric review participation",
            f"{m['heavy_shippers']} contributors with {sme.HEAVY_SHIPPER_MIN_MRS}+ merged MRs give fewer than "
            f"{sme.HEAVY_SHIPPER_MAX_APPROVALS_PER_MR} approvals per MR: {_join(hs.person)}.",
            f"{m['heavy_shippers']} high-volume shippers give fewer than {sme.HEAVY_SHIPPER_MAX_APPROVALS_PER_MR} approvals per MR, "
            "concentrating review load on a small group.",
            "Enroll high-volume shippers into CODEOWNERS / reviewer rotation to spread domain context.",
            "Rotate review assignments so high-volume authors also participate in peer reviews."))

    ia = L["inactive"]
    out.append(Finding(
        "SME", "medium", "Stale repositories & contributor turnover",
        f"{m['stale_projects']} of {m['projects_with_activity']} active-history projects are stale (>{sme.STALE_DAYS}d). "
        f"{m['inactive_people']} contributors inactive >{sme.INACTIVE_PERSON_DAYS}d: "
        + _join(f"{r.person} ({r.last_active_days:.0f}d)" for r in ia.sort_values("last_active_days").itertuples()) + ".",
        f"{m['stale_projects']} of {m['projects_with_activity']} active-history projects are stale (>{sme.STALE_DAYS}d) and "
        f"{m['inactive_people']} prior contributors have been inactive for >{sme.INACTIVE_PERSON_DAYS} days.",
        "Archive deprecated repositories and reassign CODEOWNERS where primary maintainers are inactive.",
        "Archive deprecated repositories and refresh CODEOWNERS on stale projects."))

    return out


def _iam_findings(s: "iam.IamSummary") -> list[Finding]:
    m = s.metrics
    out: list[Finding] = []
    growth = m["peak_month_mrs"] / m["first_month_mrs"] if m["first_month_mrs"] else 0
    t = (
        f"Snapshot month ({m['cohort_month']}) saw {m['month_iam_mrs']} IAM MRs "
        f"(+{m['month_grants_added']} added / -{m['month_grants_removed']} removed grants; {m['month_high_risk_added']} high-risk). "
        f"Across the full window, demand grew {growth:.1f}× to a peak of {m['peak_month_mrs']} MRs in {m['peak_month']} "
        f"({m['iam_mrs']:,} MRs and {m['iam_grants']:,} grant changes total)."
    )
    out.append(Finding(
        "IAM", "medium", "GCP IAM change demand & toil", t, t,
        "Move repeated low/medium-risk SA and group bindings to OPA/Rego policy-gated self-service.",
        "Move repeated low/medium-risk SA and group bindings to OPA/Rego policy-gated self-service."))

    t_prod = (
        f"{m['prod_self_merged']} of {m['prod_merged']} merged prod IAM MRs ({m['prod_self_merge_rate']:.1f}%) were merged by their author "
        f"({m['month_prod_self_merge_rate']:.1f}% in {m['cohort_month']}); prod p90 lead time is {m['prod_p90_hours']:.0f}h."
    )
    out.append(Finding(
        "IAM", "high" if m["prod_self_merge_rate"] >= 25 else "medium",
        "Production IAM MRs self-merged by author", t_prod, t_prod,
        "Enforce prevent-author-approval on prod IAM repos, paired with CI policy auto-merge for low-risk archetypes.",
        "Enforce prevent-author-approval on prod IAM repos, paired with CI policy auto-merge for low-risk archetypes."))

    t_risk = (
        f"{m['user_grants_added']} individual user: bindings were added ({m['month_user_grants_added']} in {m['cohort_month']}), "
        f"{m['group_sa_user_grants']} serviceAccountUser grants went to groups, and "
        f"{m['group_secretmanager_admin']} secretmanager.admin grants went to groups."
    )
    out.append(Finding(
        "IAM", "high" if m["user_grants_added"] > 0 or m["group_sa_user_grants"] > 0 else "info",
        "High-risk & direct-user IAM bindings", t_risk, t_risk,
        "Block direct user: bindings and group-level impersonation/admin grants via CI Rego policy checks.",
        "Block direct user: bindings and group-level impersonation/admin grants via CI Rego policy checks."))

    if m["no_jira_rate"] >= 10:
        t_jira = f"{m['no_jira_rate']:.0f}% of IAM MRs ({m['month_no_jira_rate']:.0f}% in {m['cohort_month']}) lack a Jira ticket key."
        out.append(Finding(
            "IAM", "info", "IAM change ticket traceability", t_jira, t_jira,
            "Enforce Jira key regex on IAM MR titles/branches via GitLab push/MR rules.",
            "Enforce Jira key regex on IAM MR titles/branches via GitLab push/MR rules."))
    return out


def _pulse_findings(p: "pulse.PulseSummary") -> list[Finding]:
    m = p.metrics
    out: list[Finding] = []
    if m["recent_unhealthy_projects"] > 0 or m["healthy_pct"] < 85:
        sev = "high" if m["healthy_pct"] < 75 or m["recent_unhealthy_projects"] >= 15 else "medium"
        txt = (
            f"{m['healthy_pct']:.1f}% of {m['projects_with_pipelines']} active-pipeline repos are healthy "
            f"(mean success rate {m['mean_success_rate']:.1f}%, p90 duration {m['p90_duration_s'] / 60:.1f}m). "
            f"{m['unhealthy_projects']} repos are unhealthy overall, including {m['recent_unhealthy_projects']} active in the last 7 days."
        )
        out.append(Finding(
            "CICD", sev, "CI/CD pipeline reliability & friction", txt, txt,
            "Triage the 7-day active unhealthy pipelines and top failing CI stages on the CI/CD Pulse page.",
            "Triage the 7-day active unhealthy pipelines and top failing CI stages on the CI/CD Pulse page."))

    if m["protection_violations"] > 0 or m["offline_runners"] > 0:
        sev = "high" if m["protection_violations"] >= 25 else "medium"
        txt = (
            f"{m['protection_violations']} repositories have default-branch protection drift; "
            f"{m['offline_runners']} of {m['total_runners']} self-managed runners are offline/stale; "
            f"{m['stale_mrs']} open MRs are stale (≥14d) and {m['merged_stale_branches']:,} already-merged branches remain uncleaned."
        )
        out.append(Finding(
            "CICD", sev, "Branch governance & runner fleet hygiene", txt, txt,
            "Standardize default-branch protection via Terraform/API, prune offline runners, and bulk-delete merged stale branches.",
            "Standardize default-branch protection, prune offline runner registrations, and clean merged stale branches."))
    return out


def _sa_findings(s: "sa.SaSummary") -> list[Finding]:
    m = s.metrics
    out: list[Finding] = []
    if m["critical_or_high"] > 0:
        sev = "high"
        txt = (
            f"Service account scan identified {m['critical_findings']} critical and {m['high_findings']} high-severity findings "
            f"across {m['unique_scopes']} scopes ({m['secret_exposures']} committed/stored key exposures, "
            f"{m['unmasked_ci_vars']} unmasked credential CI variables)."
        )
        out.append(Finding(
            "SA", sev, "Non-human identity & credential exposure risk", txt, txt,
            "Rotate and revoke committed GCP SA JSON keys immediately; migrate CI key variables to GitLab OIDC / Workload Identity Federation.",
            "Rotate committed SA keys immediately and migrate static CI key variables to Workload Identity Federation."))

    if m["expiring_30d_tokens"] > 0 or m["non_expiring_tokens"] > 0:
        txt = (
            f"{m['expiring_30d_tokens']} active access/deploy tokens expire within 30 days, and "
            f"{m['non_expiring_tokens']} active tokens have no expiration date configured."
        )
        out.append(Finding(
            "SA", "medium" if m["expiring_30d_tokens"] > 0 else "info",
            "Token rotation & expiration posture", txt, txt,
            "Rotate tokens expiring within 30 days to prevent pipeline outages and set max 365-day TTLs on non-expiring tokens.",
            "Proactively rotate tokens expiring within 30 days and enforce expiration policies on legacy tokens."))
    return out


def what_changed(rep: ExecReport) -> list[str]:
    lines = []
    for k in rep.kpis:
        if k.delta is None or abs(k.delta) < 1e-9:
            continue
        mark = {"better": "▲ better", "worse": "▼ worse", "flat": "", "none": ""}[k.trend]
        lines.append(f"[{k.area}] {k.label}: {k.fmt(k.previous)} → {k.fmt()} ({k.fmt_delta()}) vs {k.previous_month} {mark}".rstrip())
    for label, key in (
        ("Resolved single-owner projects", "resolved_single_owner"),
        ("Resolved unapproved-merge projects", "resolved_no_approval"),
    ):
        items = rep.remediation.get(key) or []
        if items:
            lines.append(f"[WINS] {label} ({len(items)}): {_join(items, 5)}")
    return lines
