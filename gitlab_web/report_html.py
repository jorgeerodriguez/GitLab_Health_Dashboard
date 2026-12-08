"""Standalone, print-optimized HTML & Markdown executive report generator.

Features:
  * Zero external JS/CSS/CDN dependencies — safe to email, archive, or view offline.
  * Crisp inline vector SVG sparklines & multi-month charts that print cleanly to PDF.
  * Strict Team-view redaction (no individual names, usernames, or unmasked personal emails).
  * Actionable remediation appendices with direct GitLab links.
"""

from __future__ import annotations

from datetime import date
from html import escape
import pandas as pd

from . import sa
from .metrics import ExecReport, Kpi, what_changed

CSS = """
:root {
  --ink: #0f172a;
  --ink-2: #334155;
  --muted: #64748b;
  --surface: #ffffff;
  --surface-alt: #f8fafc;
  --line: #e2e8f0;
  --brand: #2563eb;
  --brand-soft: #eff6ff;
  --ok: #059669;
  --ok-soft: #ecfdf5;
  --warn: #d97706;
  --warn-soft: #fffbeb;
  --err: #dc2626;
  --err-soft: #fef2f2;
}
* { box-sizing: border-box; }
body {
  font: 13.5px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  color: var(--ink);
  background: var(--surface-alt);
  margin: 0;
  padding: 28px 20px 64px;
}
.page {
  max-width: 1060px;
  margin: 0 auto;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 36px 40px 48px;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
}
.topbar {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  border-bottom: 2px solid var(--line);
  padding-bottom: 18px;
  margin-bottom: 24px;
}
h1 { font-size: 26px; letter-spacing: -0.02em; margin: 6px 0 4px; }
h2 {
  font-size: 16px;
  letter-spacing: -0.01em;
  margin: 28px 0 12px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--line);
  color: var(--ink);
}
h3 { font-size: 13.5px; margin: 18px 0 8px; color: var(--ink-2); }
.sub { color: var(--muted); font-size: 12.5px; margin: 0; }
.badges { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.badge {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: .05em;
  text-transform: uppercase;
  padding: 3px 10px;
  border-radius: 999px;
}
.badge.team { background: var(--ok-soft); color: var(--ok); }
.badge.named { background: var(--warn-soft); color: var(--warn); }
.badge.scope { background: var(--brand-soft); color: var(--brand); }
.print-btn {
  background: var(--brand);
  color: #fff;
  border: none;
  border-radius: 8px;
  padding: 8px 14px;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.print-btn:hover { opacity: 0.92; }
.kpis {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(185px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.kpi {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.kpi-head { display: flex; justify-content: space-between; align-items: baseline; gap: 6px; }
.kpi .l { font-size: 11.5px; color: var(--muted); font-weight: 600; line-height: 1.3; }
.kpi .tag { font-size: 9.5px; color: var(--muted); text-transform: uppercase; border: 1px solid var(--line); border-radius: 4px; padding: 0 4px; }
.kpi .v { font-size: 22px; font-weight: 700; letter-spacing: -0.02em; margin: 4px 0 2px; }
.kpi .d { font-size: 11.5px; font-weight: 600; }
.kpi svg { margin-top: 6px; width: 100%; height: 28px; display: block; }
.better { color: var(--ok); }
.worse { color: var(--err); }
.flat, .none { color: var(--muted); }
.charts-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
  gap: 16px;
  margin: 14px 0;
}
.chart-card {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px 16px;
  background: var(--surface);
}
.chart-title { font-size: 12.5px; font-weight: 700; color: var(--ink-2); margin-bottom: 8px; }
.wins-bar {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 10px;
  margin: 10px 0 14px;
}
.win-pill {
  background: var(--surface-alt);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12.5px;
}
.win-pill strong { font-size: 16px; display: block; }
.f {
  border: 1px solid var(--line);
  border-left: 4px solid var(--line);
  border-radius: 8px;
  padding: 10px 14px;
  margin: 10px 0;
  background: var(--surface);
}
.f.high { border-left-color: var(--err); }
.f.medium { border-left-color: var(--warn); }
.f.info { border-left-color: var(--brand); }
.f-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 3px; }
.f-head b { font-size: 13.5px; }
.f-area { font-size: 10.5px; font-weight: 700; color: var(--muted); text-transform: uppercase; }
.f-act { color: var(--ink-2); font-size: 12.5px; margin-top: 5px; background: var(--surface-alt); padding: 5px 8px; border-radius: 5px; }
table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 8px 0 16px; }
th, td { border-bottom: 1px solid var(--line); padding: 6px 8px; text-align: left; vertical-align: top; }
th { background: var(--surface-alt); color: var(--ink-2); font-weight: 600; font-size: 11.5px; }
a { color: var(--brand); text-decoration: none; }
a:hover { text-decoration: underline; }
ul { padding-left: 20px; margin: 8px 0; }
li { margin: 4px 0; }
.note { color: var(--muted); font-size: 11.5px; margin-top: 24px; border-top: 1px solid var(--line); padding-top: 12px; }
@page { size: letter; margin: 12mm; }
@media print {
  * { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
  body { background: #fff; padding: 0; font-size: 11px; }
  .page { max-width: none; border: none; box-shadow: none; padding: 0; }
  .no-print { display: none !important; }
  h2, h3 { break-after: avoid; }
  .kpi, .f, .chart-card, table { break-inside: avoid; }
}
"""


def _svg_sparkline(history: list[tuple[str, float]], trend: str) -> str:
    if len(history) < 2:
        return ""
    vals = [float(v) for _, v in history]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) if hi > lo else 1.0
    w, h = 160.0, 26.0
    pts = []
    for idx, v in enumerate(vals):
        x = 4.0 + (w - 8.0) * idx / (len(vals) - 1)
        y = h - 4.0 - (h - 8.0) * ((v - lo) / span)
        pts.append((x, y))
    stroke = "#059669" if trend == "better" else ("#dc2626" if trend == "worse" else "#2563eb")
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{pts[0][0]:.1f},{h:.1f} " + poly + f" {pts[-1][0]:.1f},{h:.1f}"
    lx, ly = pts[-1]
    return (
        f'<svg viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="none" aria-hidden="true">'
        f'<polygon points="{area}" fill="{stroke}" fill-opacity="0.10"/>'
        f'<polyline points="{poly}" fill="none" stroke="{stroke}" stroke-width="1.8" stroke-linecap="round"/>'
        f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2.6" fill="{stroke}"/>'
        f"</svg>"
    )


def _svg_bar_trend(labels: list[str], series_a: list[float], name_a: str, color_a: str,
                   line_b: list[float] | None = None, name_b: str = "", color_b: str = "#d97706") -> str:
    if not labels or not series_a:
        return '<p class="sub">No time-series data available.</p>'
    w, h = 460.0, 175.0
    pad_l, pad_r, pad_t, pad_b = 36.0, 34.0, 18.0, 28.0
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b
    max_a = max(max(series_a), 1.0)
    n = len(labels)
    slot = pw / max(n, 1)
    bar_w = min(22.0, slot * 0.58)

    elems = [
        f'<line x1="{pad_l}" y1="{pad_t + ph}" x2="{pad_l + pw}" y2="{pad_t + ph}" stroke="#cbd5e1" stroke-width="1"/>',
        f'<text x="{pad_l - 4}" y="{pad_t + 8}" text-anchor="end" font-size="9.5" fill="#64748b">{max_a:,.0f}</text>',
        f'<text x="{pad_l - 4}" y="{pad_t + ph}" text-anchor="end" font-size="9.5" fill="#64748b">0</text>',
    ]
    for i, (lbl, val) in enumerate(zip(labels, series_a)):
        cx = pad_l + slot * (i + 0.5)
        bh = ph * (max(val, 0.0) / max_a)
        bx = cx - bar_w / 2
        by = pad_t + ph - bh
        elems.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="2" fill="{color_a}"/>')
        if n <= 8 or i % 2 == 0 or i == n - 1:
            short_lbl = escape(str(lbl)[-5:])
            elems.append(f'<text x="{cx:.1f}" y="{h - 8}" text-anchor="middle" font-size="9.5" fill="#64748b">{short_lbl}</text>')

    legend = f'<span style="color:{color_a};font-weight:600">■ {escape(name_a)}</span>'
    if line_b and len(line_b) == n:
        max_b = max(max(line_b), 1.0)
        pts = []
        for i, val in enumerate(line_b):
            cx = pad_l + slot * (i + 0.5)
            cy = pad_t + ph - ph * (max(val, 0.0) / max_b)
            pts.append(f"{cx:.1f},{cy:.1f}")
        elems.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color_b}" stroke-width="2"/>')
        for pt in pts:
            px_s, py_s = pt.split(",")
            elems.append(f'<circle cx="{px_s}" cy="{py_s}" r="2.6" fill="{color_b}"/>')
        elems.append(f'<text x="{pad_l + pw + 4}" y="{pad_t + 8}" font-size="9.5" fill="{color_b}">{max_b:.0f}</text>')
        legend += f' &nbsp;·&nbsp; <span style="color:{color_b};font-weight:600">● {escape(name_b)}</span>'

    return (
        f'<div style="font-size:11px;margin-bottom:4px">{legend}</div>'
        f'<svg viewBox="0 0 {w:.0f} {h:.0f}" style="width:100%;height:auto;display:block">{"".join(elems)}</svg>'
    )


def _render_kpi_card(k: Kpi) -> str:
    delta_txt = (
        f"{k.fmt_delta()} vs {k.previous_month}"
        if k.delta is not None and k.previous_month
        else (k.fmt_delta() if k.delta is not None else "baseline")
    )
    spark = _svg_sparkline(k.history, k.trend)
    return (
        f'<div class="kpi">'
        f'<div><div class="kpi-head"><div class="l">{escape(k.label)}</div>'
        f'<span class="tag">{escape(k.kind)}</span></div>'
        f'<div class="v">{escape(k.fmt())}</div>'
        f'<div class="d {k.trend}">{escape(delta_txt)}</div></div>'
        f"{spark}</div>"
    )


def _html_table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return '<p class="sub">None recorded in this snapshot.</p>'
    th = "".join(f"<th>{escape(h)}</th>" for h in headers)
    tr = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"


def _link(text: object, url: object) -> str:
    label = escape(str(text or ""))
    href = str(url or "").strip()
    if href.startswith("http"):
        return f'<a href="{escape(href)}" target="_blank" rel="noopener">{label}</a>'
    return label


def _render_appendices(rep: ExecReport, named: bool) -> str:
    sections: list[str] = []

    # 1. Active Single-Owner & Unapproved Repositories
    if rep.sme is not None and not rep.sme.projects.empty:
        pt = rep.sme.projects.copy()
        if rep.subgroup and "subgroup" in pt.columns:
            pt = pt[pt["subgroup"] == rep.subgroup]
        active_so = pt[
            (pt["owner_share"].fillna(0) >= 70.0)
            & (pt["last_active_days"].fillna(9999) <= 90)
        ].sort_values(["mrs", "owner_share"], ascending=[False, False]).head(12)

        if not active_so.empty:
            if named:
                headers = ["Repository", "Primary Maintainer", "Share", "Bus Factor", "MRs (12M)", "Approvals"]
                rows = [
                    [
                        _link(r.short, getattr(r, "web_url", "")),
                        escape(str(r.owner or "–")),
                        f"{r.owner_share:.1f}%",
                        str(int(r.bus_factor)),
                        f"{r.mrs:.0f}",
                        f"{r.approvals:.0f}",
                    ]
                    for r in active_so.itertuples()
                ]
            else:
                headers = ["Repository", "Top Owner Share", "Bus Factor", "MRs (12M)", "Approvals"]
                rows = [
                    [
                        _link(r.short, getattr(r, "web_url", "")),
                        f"{r.owner_share:.1f}%",
                        str(int(r.bus_factor)),
                        f"{r.mrs:.0f}",
                        f"{r.approvals:.0f}",
                    ]
                    for r in active_so.itertuples()
                ]
            sections.append(f"<h3>Active Single-Owner Repositories (Top {len(rows)})</h3>" + _html_table(headers, rows))

    # 2. High-Risk GCP IAM Grants Added
    if rep.iam is not None and not rep.iam.grants.empty:
        added = rep.iam.grants[(rep.iam.grants["action"] == "added") & (rep.iam.grants["risk_tier"] == "high")].copy()
        added = added.drop_duplicates(["url", "role", "member"]).sort_values("created_at", ascending=False).head(10)
        if not added.empty:
            headers = ["Opened", "Repo", "Env", "High-Risk Role", "Principal"]
            rows = []
            for r in added.itertuples():
                mem = str(r.member) if named else sa.mask_identity_for_team(r.member, r.member_type)
                rows.append([
                    escape(str(r.created_at)[:10]),
                    _link(f"{r.repo}!{r.iid}", r.url),
                    escape(str(r.env)),
                    escape(str(r.role)),
                    escape(mem),
                ])
            sections.append(f"<h3>Recent High-Risk GCP IAM Grants ({len(rows)})</h3>" + _html_table(headers, rows))

    # 3. Active Unhealthy CI/CD Pipelines (7d)
    if rep.pulse is not None and rep.pulse.available and not rep.pulse.pipelines.empty:
        pip = rep.pulse.pipelines
        unhealthy = pip[pip["category"] == "unhealthy"].copy()
        if "last_run_dt" in unhealthy.columns and pd.notna(pip["last_run_dt"].max()):
            unhealthy = unhealthy[unhealthy["last_run_dt"] >= pip["last_run_dt"].max() - pd.Timedelta(days=7)]
        unhealthy = unhealthy.sort_values("success_rate").head(10)
        if not unhealthy.empty:
            headers = ["Project", "Success Rate", "Latest Status", "Reason"]
            rows = [
                [
                    _link(r.project_path, getattr(r, "web_url", "")),
                    f"{r.success_rate:.1f}%" if pd.notna(r.success_rate) else "n/a",
                    escape(str(r.last_status or "–")),
                    escape(str(r.reason or "")),
                ]
                for r in unhealthy.itertuples()
            ]
            sections.append(f"<h3>Active Unhealthy CI/CD Pipelines — Last 7 Days ({len(rows)})</h3>" + _html_table(headers, rows))

    # 4. Critical / High Service Account Findings & Expiring Tokens
    if rep.sa is not None and rep.sa.available and not rep.sa.findings.empty:
        crit_hi = rep.sa.findings[rep.sa.findings["severity"].isin(["critical", "high"])].sort_values("severity_rank", ascending=False).head(10)
        if not crit_hi.empty:
            headers = ["Severity", "Type", "Identity", "Scope Path", "Location"]
            rows = []
            for r in crit_hi.itertuples():
                ident_disp = str(r.identity) if named else sa.mask_identity_for_team(r.identity, r.identity_type)
                rows.append([
                    f"<strong>{escape(r.severity.upper())}</strong>",
                    escape(str(r.identity_type)),
                    escape(ident_disp),
                    _link(r.scope_path, getattr(r, "web_url", "")),
                    escape(str(r.location)[:60]),
                ])
            sections.append(f"<h3>Critical & High Service Account / Credential Findings ({len(rows)})</h3>" + _html_table(headers, rows))

    if not sections:
        return ""
    return "<h2>Actionable Triage Appendices</h2>" + "".join(sections)


def render(rep: ExecReport, named: bool) -> str:
    """Render a complete self-contained HTML executive report (Team or Named edition)."""
    badge_cls = "named" if named else "team"
    view_lbl = "Leadership Edition (Named)" if named else "Team Edition (Anonymized)"
    scope_badge = f'<span class="badge scope">Subgroup: {escape(rep.subgroup)}</span>' if rep.subgroup else ""
    src = " · ".join(f"{k.upper()} as of {v or '?'}" for k, v in rep.sources.items())

    domain_groups = [
        ("SME", "Contributors, Ownership & Review Depth"),
        ("CICD", "CI/CD Pipeline Reliability & Repo Hygiene"),
        ("IAM", "GCP IAM Governance & Velocity"),
        ("SA", "Service Accounts, Tokens & Credential Security"),
    ]
    kpi_sections = []
    for area, heading in domain_groups:
        ks = [k for k in rep.kpis if k.area == area]
        if not ks:
            continue
        cards = "".join(_render_kpi_card(k) for k in ks)
        kpi_sections.append(f"<h3>{escape(heading)}</h3><div class=\"kpis\">{cards}</div>")

    # Inline SVG Trend Charts
    chart_cards = []
    if rep.sme is not None and not rep.sme.monthly_activity.empty:
        ma = rep.sme.monthly_activity.tail(12)
        svg_sme = _svg_bar_trend(
            list(ma["month"]),
            list(ma["mrs_merged"]),
            "MRs Merged",
            "#2563eb",
            list(ma["comments_per_100_approvals"]),
            "Comments / 100 Approvals",
            "#d97706",
        )
        chart_cards.append(f'<div class="chart-card"><div class="chart-title">12-Month Delivery Throughput & Review Depth</div>{svg_sme}</div>')

    if rep.iam is not None and not rep.iam.monthly_grants.empty:
        mg = rep.iam.monthly_grants.tail(12)
        svg_iam = _svg_bar_trend(
            list(mg["month"]),
            list(mg["added"]),
            "Grants Added",
            "#2563eb",
            list(mg["high_added"]),
            "High-Risk Added",
            "#dc2626",
        )
        chart_cards.append(f'<div class="chart-card"><div class="chart-title">Monthly GCP IAM Grant Volume & High-Risk Additions</div>{svg_iam}</div>')
    elif rep.pulse is not None and not rep.pulse.history_trends.empty:
        tr = rep.pulse.history_trends.tail(12)
        svg_p = _svg_bar_trend(
            [str(x)[:10] for x in tr["date_label"]],
            list(tr["healthy_pct"]),
            "Healthy CI Projects (%)",
            "#059669",
        )
        chart_cards.append(f'<div class="chart-card"><div class="chart-title">CI/CD Healthy Projects Trend (%)</div>{svg_p}</div>')

    charts_block = f'<h2>Multi-Month Trajectories</h2><div class="charts-grid">{"".join(chart_cards)}</div>' if chart_cards else ""

    # Remediation Wins vs Carryover
    rem_block = ""
    if rep.remediation:
        r = rep.remediation
        rem_block = (
            '<div class="wins-bar">'
            f'<div class="win-pill"><strong class="better">{len(r.get("resolved_single_owner", []))}</strong>Single-Owner Repos Resolved</div>'
            f'<div class="win-pill"><strong>{r.get("carryover_single_owner_count", 0)}</strong>Single-Owner Carryover</div>'
            f'<div class="win-pill"><strong class="better">{len(r.get("resolved_no_approval", []))}</strong>Unapproved-Merge Repos Fixed</div>'
            f'<div class="win-pill"><strong>{r.get("carryover_no_approval_count", 0)}</strong>Unapproved-Merge Carryover</div>'
            "</div>"
        )

    changed = what_changed(rep)
    changes_html = (
        "<ul>" + "".join(f"<li>{escape(x)}</li>" for x in changed) + "</ul>"
        if changed
        else '<p class="sub">No earlier snapshot available to compute deltas yet.</p>'
    )

    findings_html = "".join(
        f'<div class="f {f.severity}">'
        f'<div class="f-head"><b>{escape(f.title)}</b><span class="f-area">{escape(f.area)} · {escape(f.severity)}</span></div>'
        f'<div>{escape(f.text(named))}</div>'
        + (f'<div class="f-act"><strong>Recommended action:</strong> {escape(f.action(named))}</div>' if f.action(named) else "")
        + "</div>"
        for f in rep.findings
    )

    actions_html = "<ul>" + "".join(
        f"<li><strong>[{escape(f.area)}]</strong> {escape(f.action(named))}</li>"
        for f in rep.findings
        if f.action(named) and f.severity != "info"
    ) + "</ul>"

    appendices_html = _render_appendices(rep, named)
    notes = (
        "Methodology: Accounts belonging to the same engineer are unified via identities.toml prior to scoring; bots and outside "
        "collaborators are excluded from contributor rankings. Flow KPIs measure activity within the snapshot month; Posture KPIs "
        "measure structural risk at snapshot time. Team Edition redacts all individual names, usernames, and personal email handles."
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GitLab Executive Report · {escape(rep.month)}</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
  <div class="topbar">
    <div>
      <div class="badges">
        <span class="badge {badge_cls}">{escape(view_lbl)}</span>
        {scope_badge}
      </div>
      <h1>GitLab Health &amp; Engineering Intelligence · {escape(rep.month)}</h1>
      <p class="sub">Sources: {escape(src)} · Generated {date.today().isoformat()}</p>
    </div>
    <button type="button" class="print-btn no-print" onclick="window.print()">🖨 Print / Save as PDF</button>
  </div>

  <h2>Key Performance &amp; Risk Indicators</h2>
  {"".join(kpi_sections)}

  {charts_block}

  <h2>What Changed &amp; Remediation Progress</h2>
  {rem_block}
  {changes_html}

  <h2>Prioritized Findings</h2>
  {findings_html}

  <h2>Recommended Leadership Actions</h2>
  {actions_html}

  {appendices_html}

  <p class="note">{escape(notes)}</p>
</div>
</body>
</html>"""


def render_markdown_digest(rep: ExecReport, named: bool = False) -> str:
    """Render a concise Markdown / Slack-ready executive summary digest."""
    edition = "Leadership (Named)" if named else "Team (Anonymized)"
    scope = f" · Subgroup: `{rep.subgroup}`" if rep.subgroup else ""
    lines = [
        f"# GitLab Health Digest · {rep.month} ({edition}{scope})",
        "",
        "## Headline KPIs",
    ]
    for k in rep.kpis:
        delta = f" ({k.fmt_delta()} vs {k.previous_month})" if k.delta is not None and k.previous_month else ""
        icon = "🟢" if k.trend == "better" else ("🔴" if k.trend == "worse" else "⚪")
        lines.append(f"- {icon} **[{k.area}] {k.label}**: **{k.fmt()}**{delta}")

    changed = what_changed(rep)
    if changed:
        lines += ["", "## Key Month-over-Month Shifts"]
        for c in changed[:10]:
            lines.append(f"- {c}")

    high_med = [f for f in rep.findings if f.severity in ("high", "medium")]
    if high_med:
        lines += ["", "## Priority Findings & Actions"]
        for f in high_med:
            sev_icon = "🔴" if f.severity == "high" else "🟠"
            lines.append(f"- {sev_icon} **[{f.area}] {f.title}**: {f.text(named)}")
            if f.action(named):
                lines.append(f"  - *Action*: {f.action(named)}")

    lines.append("")
    return "\n".join(lines)
