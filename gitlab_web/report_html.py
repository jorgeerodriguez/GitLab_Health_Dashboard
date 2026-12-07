"""Standalone HTML export of the executive report (print it to PDF from the browser)."""

from datetime import date
from html import escape

from .metrics import ExecReport, what_changed

CSS = """
:root{--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--brand:#2563eb;--ok:#059669;--warn:#d97706;--err:#dc2626}
*{box-sizing:border-box}body{font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);max-width:980px;margin:0 auto;padding:32px 28px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:30px 0 10px;border-bottom:1px solid var(--line);padding-bottom:6px}
.sub{color:var(--muted);font-size:13px;margin:0 0 18px}.badge{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;
background:#eff6ff;color:var(--brand);padding:3px 9px;border-radius:99px}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:10px}
.kpi{border:1px solid var(--line);border-radius:10px;padding:10px 12px}.kpi .l{font-size:12px;color:var(--muted);font-weight:600}
.kpi .v{font-size:24px;font-weight:700;letter-spacing:-.02em}.kpi .d{font-size:12px;font-weight:600}
.better{color:var(--ok)}.worse{color:var(--err)}.flat,.none{color:var(--muted)}
.f{border-left:4px solid var(--line);padding:6px 12px;margin:10px 0}.f.high{border-color:var(--err)}.f.medium{border-color:var(--warn)}.f.info{border-color:var(--brand)}
.f b{display:block}.f .a{color:var(--muted);font-size:13px;margin-top:2px}
ul{padding-left:20px}li{margin:3px 0}.note{color:var(--muted);font-size:12.5px}
@media print{body{padding:0;max-width:none;font-size:11.5px}h2{break-after:avoid}.f,.kpi{break-inside:avoid}}
"""


def render(rep: ExecReport, named: bool) -> str:
    view = "Named view (leadership)" if named else "Team view (no individuals named)"
    kpis = "".join(
        f'<div class="kpi"><div class="l">{escape(k.label)}</div><div class="v">{k.fmt()}</div>'
        f'<div class="d {k.trend}">{escape(k.fmt_delta() + " vs " + k.previous_month) if k.delta is not None else "no earlier snapshot"}</div></div>'
        for k in rep.kpis)
    changed = what_changed(rep)
    changes = ("<ul>" + "".join(f"<li>{escape(x)}</li>" for x in changed) + "</ul>") if changed else \
        '<p class="note">No earlier snapshot to compare with yet. Changes appear once the next month is added.</p>'
    findings = "".join(
        f'<div class="f {f.severity}"><b>{escape(f.title)}</b>{escape(f.text(named))}</div>' for f in rep.findings)
    actions = "<ul>" + "".join(f"<li>{escape(f.action(named))}</li>" for f in rep.findings if f.action(named) and f.severity != "info") + "</ul>"
    src = ", ".join(f"{k.replace('_mrs','').upper()} as of {v or '?'}" for k, v in rep.sources.items())
    notes = ("Contributor totals are minimums: the export lists only the top 5 contributors per project. Accounts of the same person "
             "are merged; bots and outside accounts are excluded from people rankings. Changes compare with the previous snapshot "
             "and use rolling activity windows, so read them as direction, not exact counts.")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>GitLab Executive Report {escape(rep.month)}</title><style>{CSS}</style></head><body>
<span class="badge">{escape(view)}</span><h1>GitLab Executive Report · {escape(rep.month)}</h1>
<p class="sub">Data: {escape(src)} · Generated {date.today().isoformat()}</p>
<h2>Key indicators</h2><div class="kpis">{kpis}</div>
<h2>What changed</h2>{changes}
<h2>Findings</h2>{findings}
<h2>Recommended actions</h2>{actions}
<p class="note">{escape(notes)}</p></body></html>"""
