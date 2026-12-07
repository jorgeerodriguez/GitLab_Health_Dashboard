"""KPIs, auto-generated findings and recommended actions for the executive report.

Every number on the executive page comes from a KPI defined here, with its
definition attached, so a figure can always be traced and explained.
"""

from dataclasses import dataclass, field
from functools import lru_cache

from . import iam, sme, snapshots
from .identities import Identities, load_identities
from .paths import IDENTITIES_FILE


@dataclass
class Kpi:
    key: str
    label: str
    value: float
    unit: str            # int | pct | hours | ratio
    area: str            # SME | IAM
    good: str            # "down" (lower is better) | "up" | "" (neutral)
    definition: str
    previous: float | None = None
    previous_month: str | None = None

    @property
    def delta(self) -> float | None:
        return None if self.previous is None else self.value - self.previous

    def fmt(self, v: float | None = None) -> str:
        v = self.value if v is None else v
        return {"int": f"{v:,.0f}", "pct": f"{v:.1f}%", "hours": f"{v:,.0f}h", "ratio": f"{v:.2f}"}[self.unit]

    def fmt_delta(self) -> str | None:
        d = self.delta
        if d is None:
            return None
        s = {"int": f"{d:+,.0f}", "pct": f"{d:+.1f} pts", "hours": f"{d:+,.0f}h", "ratio": f"{d:+.2f}"}[self.unit]
        return s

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
    team: str            # text for the team, patterns only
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
    sources: dict = field(default_factory=dict)       # dataset -> as_of
    previous: dict = field(default_factory=dict)      # dataset -> previous month used for deltas
    sme: "sme.SmeSummary | None" = None
    iam: "iam.IamSummary | None" = None


def _join(names, limit=6) -> str:
    names = [str(n) for n in names]
    shown = names[:limit] + ([f"+{len(names) - limit} more"] if len(names) > limit else [])
    return ", ".join(shown)


@lru_cache(maxsize=16)
def _sme_summary(month: str, ident_mtime: float, snap_version: float) -> "sme.SmeSummary":
    return sme.summarize(snapshots.read(month, "sme"), _ident())


@lru_cache(maxsize=16)
def _iam_summary(month: str, snap_version: float) -> "iam.IamSummary":
    return iam.summarize(snapshots.read(month, "iam_mrs"), snapshots.read(month, "iam_grants"))


def _ident() -> Identities:
    return load_identities(IDENTITIES_FILE)


def sme_summary(month: str) -> "sme.SmeSummary":
    mt = IDENTITIES_FILE.stat().st_mtime if IDENTITIES_FILE.exists() else 0.0
    return _sme_summary(month, mt, snapshots.version(month))


def iam_summary(month: str) -> "iam.IamSummary":
    return _iam_summary(month, snapshots.version(month))


_SME_KPIS = [
    ("mrs_merged", "MRs merged (people)", "int", "up", "Merged MRs summed over the top-5 contributors per project, bots excluded. A minimum."),
    ("comments_per_100_approvals", "Review comments per 100 approvals", "ratio", "up", "Human review comments ÷ human approvals × 100. Measures review depth."),
    ("single_owner_projects", "Single-owner projects", "int", "down", f"Projects where one person holds ≥{sme.SINGLE_OWNER_SHARE:.0f}% of expertise, after merging a person's accounts."),
    ("no_approval_projects", "Projects merging without approval", "int", "down", "Projects with merged MRs and no recorded approvals."),
    ("stale_projects", "Stale projects", "int", "down", f"Projects with no activity for more than {sme.STALE_DAYS} days."),
]
_IAM_KPIS = [
    ("iam_mrs", "IAM merge requests (YTD)", "int", "", "MRs that changed GCP IAM in audacy-inc/gcp since 1 Jan."),
    ("prod_self_merge_rate", "Prod self-merge rate", "pct", "down", "Merged prod IAM MRs where author = merger."),
    ("prod_p90_hours", "Prod p90 lead time", "hours", "down", "90th percentile of created→merged hours, merged prod IAM MRs."),
    ("user_grants_added", "Direct user: grants added", "int", "down", "Grant changes adding an individual user: binding instead of a group."),
    ("no_jira_rate", "IAM MRs without a Jira key", "pct", "down", "Share of IAM MRs with no Jira key in title or branch."),
]


def build(month: str) -> ExecReport:
    rep = ExecReport(month=month)

    def add(specs, summary_fn, dataset, area):
        if not snapshots.has(month, dataset):
            return None
        cur = summary_fn(month)
        prev_month = snapshots.previous_with(month, dataset)
        prev = summary_fn(prev_month) if prev_month else None
        for key, label, unit, good, definition in specs:
            rep.kpis.append(Kpi(key, label, cur.metrics[key], unit, area, good, definition,
                                prev.metrics[key] if prev else None, prev_month))
        man = snapshots.manifest(month)["datasets"].get(dataset, {})
        rep.sources[dataset] = man.get("as_of", "")
        rep.previous[dataset] = prev_month
        return cur

    rep.sme = add(_SME_KPIS, sme_summary, "sme", "SME")
    rep.iam = add(_IAM_KPIS, iam_summary, "iam_mrs", "IAM")
    if rep.sme:
        rep.findings += _sme_findings(rep.sme)
    if rep.iam:
        rep.findings += _iam_findings(rep.iam)
    order = {"high": 0, "medium": 1, "info": 2}
    rep.findings.sort(key=lambda f: order[f.severity])
    return rep


def _sme_findings(s: "sme.SmeSummary") -> list[Finding]:
    m, L = s.metrics, s.lists
    out: list[Finding] = []

    tc = L["top_commenters"]
    out.append(Finding(
        "SME", "high" if m["comments_per_100_approvals"] < 40 else "medium", "Review depth is thin",
        f"People left {m['review_comments']:,.0f} review comments against {m['approvals']:,.0f} approvals "
        f"({m['comments_per_100_approvals']:.0f} per 100). {" and ".join(tc.person)} wrote {m['top2_comment_share']:.0f}% of them. "
        f"{m['no_comment_approvers']} people with {sme.NO_COMMENT_MIN_APPROVALS}+ approvals never commented: {_join(L['no_comment'].person)}. "
        f"Bots left {m['bot_comments']:,.0f} comments.",
        f"People left {m['review_comments']:,.0f} review comments against {m['approvals']:,.0f} approvals "
        f"({m['comments_per_100_approvals']:.0f} per 100). Two people wrote {m['top2_comment_share']:.0f}% of them, and "
        f"{m['no_comment_approvers']} frequent approvers never left a comment. Bots left {m['bot_comments']:,.0f}.",
        "Set a norm that approvals on larger MRs carry at least one substantive comment; start with the highest-volume approvers.",
        "Agree a team norm that approvals on larger MRs carry at least one substantive comment."))

    oc = L["owner_counts"]
    top_line = ", ".join(f"{p} {n}" for p, n in oc.head(4).items())
    out.append(Finding(
        "SME", "high" if m["single_owner_projects"] >= 20 else "medium", "Projects depend on one person",
        f"{m['single_owner_projects']} projects have one person holding ≥{sme.SINGLE_OWNER_SHARE:.0f}% of the expertise ({top_line}).",
        f"{m['single_owner_projects']} projects have one person holding ≥{sme.SINGLE_OWNER_SHARE:.0f}% of the expertise; "
        f"the largest single holder owns {m['top_owner_projects']} of them.",
        "Pair the biggest single owner with a second owner on their modules, starting with those that also merge without approval.",
        "Assign a second owner to the single-owner projects, starting with the ones that also merge without approval."))

    na = L["no_approval"]
    out.append(Finding(
        "SME", "high" if m["no_approval_projects"] >= 10 else "medium", "Merges without recorded approval",
        f"{m['no_approval_projects']} projects have merged MRs and no approvals: {_join(na.short)}.",
        f"{m['no_approval_projects']} projects have merged MRs and no approvals: {_join(na.short)}.",
        "Require approvals on these projects (protected-branch rule: at least 1 approval).",
        "Require approvals on these projects (protected-branch rule: at least 1 approval)."))

    hs = L["heavy_shippers"]
    out.append(Finding(
        "SME", "medium", "Heavy shippers barely review",
        f"{m['heavy_shippers']} people with {sme.HEAVY_SHIPPER_MIN_MRS}+ merged MRs give fewer than {sme.HEAVY_SHIPPER_MAX_APPROVALS_PER_MR} approvals per MR: "
        f"{_join(hs.person)}.",
        f"{m['heavy_shippers']} people who ship a lot take almost no review load, which concentrates reviewing on a few others.",
        "Ask these contributors to take regular reviews to spread the load.",
        "Rotate review duty so heavy shippers also review."))

    ia, st = L["inactive"], L["stale"]
    out.append(Finding(
        "SME", "medium", "Inactive contributors and stale projects",
        f"{m['stale_projects']} of {m['projects_with_activity']} projects are stale (>{sme.STALE_DAYS}d). "
        f"{m['inactive_people']} people inactive >{sme.INACTIVE_PERSON_DAYS}d: "
        + _join(f"{r.person} ({r.last_active_days:.0f}d)" for r in ia.sort_values("last_active_days").itertuples()) + ".",
        f"{m['stale_projects']} of {m['projects_with_activity']} projects are stale (>{sme.STALE_DAYS}d) and "
        f"{m['inactive_people']} contributors have been inactive for more than {sme.INACTIVE_PERSON_DAYS} days.",
        "Check in with recently inactive people; reassign or archive projects owned by long-inactive contributors.",
        "Assign an owner to stale projects or archive them."))

    lg = L["large_mr"]
    out.append(Finding(
        "SME", "info", "Larger MRs",
        f"{m['large_mr_people']} people average ≥{sme.LARGE_MR_COMMITS:.0f} commits per MR: {_join(lg.person)}.",
        f"{m['large_mr_people']} contributors average ≥{sme.LARGE_MR_COMMITS:.0f} commits per MR. Smaller MRs are easier to review.",
        "Encourage smaller MRs.", "Encourage smaller MRs."))
    return out


def _iam_findings(s: "iam.IamSummary") -> list[Finding]:
    m = s.metrics
    out: list[Finding] = []
    growth = m["peak_month_mrs"] / m["first_month_mrs"] if m["first_month_mrs"] else 0
    t = (f"IAM demand grew {growth:.1f}× from {m['first_month_mrs']} MRs in the first month to {m['peak_month_mrs']} in "
         f"{m['peak_month']}" + ("" if m['last_full_month'] == m['peak_month'] else f"; the last full month ({m['last_full_month']}) had {m['last_full_month_mrs']}") + ". "
         f"{m['iam_mrs']:,} IAM MRs and {m['iam_grants']:,} grant changes so far this year.")
    out.append(Finding("IAM", "medium", "IAM request volume", t, t,
                       "Move the repeated request patterns to declarative, policy-gated self-service (see the proposal).",
                       "Move the repeated request patterns to declarative, policy-gated self-service (see the proposal)."))
    t = (f"{m['prod_self_merged']} of {m['prod_merged']} merged prod IAM MRs ({m['prod_self_merge_rate']:.1f}%) were merged by their author; "
         f"p90 created→merged for prod is {m['prod_p90_hours']:.0f}h.")
    out.append(Finding("IAM", "high", "Prod IAM changes are mostly self-merged", t, t,
                       "Enforce author-cannot-approve in prod, paired with auto-merge for policy-validated low-risk changes.",
                       "Enforce author-cannot-approve in prod, paired with auto-merge for policy-validated low-risk changes."))
    t = (f"{m['user_grants_added']} individual user: bindings were added this year and {m['group_sa_user_grants']} serviceAccountUser grants "
         f"went to groups; {m['group_secretmanager_admin']} secretmanager.admin grants went to groups.")
    out.append(Finding("IAM", "high", "Risky grant patterns", t, t,
                       "Block direct user: bindings and group-held admin/impersonation roles in CI.",
                       "Block direct user: bindings and group-held admin/impersonation roles in CI."))
    t = f"{m['no_jira_rate']:.0f}% of IAM MRs carry no Jira key, which weakens traceability."
    out.append(Finding("IAM", "info", "Traceability", t, t, "Require a ticket key on IAM MRs.", "Require a ticket key on IAM MRs."))
    return out


def what_changed(rep: ExecReport) -> list[str]:
    lines = []
    for k in rep.kpis:
        if k.delta is None or abs(k.delta) < 1e-9:
            continue
        mark = {"better": "▲ better", "worse": "▼ worse", "flat": "", "none": ""}[k.trend]
        lines.append(f"{k.label}: {k.fmt(k.previous)} → {k.fmt()} ({k.fmt_delta()}) vs {k.previous_month} {mark}".rstrip())
    return lines
