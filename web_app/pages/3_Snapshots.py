import common  # noqa: F401
import pandas as pd
import streamlit as st

from datetime import date

from gitlab_web import jobs, metrics, snapshots
from gitlab_web.paths import DATA_DIR, IDENTITIES_FILE

month, named = common.setup("Snapshots")
st.title("Snapshots & data health")

rows = []
for m in snapshots.list_snapshots():
    ds = snapshots.manifest(m)["datasets"]
    rows.append({"month": m, **{k: ds[k].get("as_of") or "yes" if k in ds else "–" for k in snapshots.DATASETS},
                 "note": snapshots.manifest(m).get("note", "")})
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
st.caption(f"Stored in {DATA_DIR}. Reports read only from here; nothing calls GitLab when a page loads.")

def _fmt(sec: float | None) -> str:
    if sec is None:
        return "–"
    sec = int(sec)
    return f"{sec // 3600}h {sec % 3600 // 60:02d}m" if sec >= 3600 else f"{sec // 60}m {sec % 60:02d}s"


def _render_job(job: dict) -> None:
    label = {"running": "⏳ Running", "done": "✅ Finished", "failed": "❌ Failed", "cancelled": "⏹ Cancelled"}[job["state"]]
    st.markdown(f"**{label}**: snapshot {job['month']} · {job['phase']}")
    st.progress(job["progress"])
    c = st.columns(4)
    c[0].metric("Projects read", f"{job['projects_done']}" + (f" / ~{job['projects_total']}" if job["projects_total"] else ""))
    c[1].metric("Errors", job["errors"])
    c[2].metric("Elapsed", _fmt(job["elapsed"]))
    c[3].metric("Time left (rough)", _fmt(job["eta"]) if job["state"] == "running" else "–")
    with st.expander("Log"):
        st.code("\n".join(job["tail"]) or "(empty)", language="text")


def _poll_job() -> None:
    job = jobs.status()
    if job is None:
        return
    _render_job(job)
    if job["state"] == "running":
        c1, _ = st.columns([1, 3])
        if c1.button("Cancel collection", key="cancel_job"):
            jobs.cancel()
            st.rerun()
    elif st.session_state.pop("job_was_running", False):
        st.rerun()   # job just ended: reload so the snapshot list and every page pick up the new data
    if job["state"] == "running":
        st.session_state["job_was_running"] = True


st.subheader("Collect data")
st.caption("Runs the SME and GCP IAM collectors (read-only GitLab API calls with the token in .env) and saves the result as "
           "a snapshot. SME reads ~200 projects and takes about an hour. You can leave this page or close the browser; "
           "it keeps running in the background.")
running = jobs.is_running()
with st.form("collect_form", border=True):
    a, b = st.columns(2)
    target = a.text_input("Snapshot month (YYYY-MM)", value=date.today().strftime("%Y-%m"), disabled=running)
    scope = b.radio("What to collect", ["SME + IAM", "SME only", "IAM only"], horizontal=True, disabled=running)
    only = {"SME + IAM": None, "SME only": "sme", "IAM only": "iam"}[scope]
    existing = [d for d in snapshots.DATASETS if snapshots.has(target, d)] if len(target) == 7 else []
    replace = [d for d in existing if only is None or (only == "sme" and d == "sme") or (only == "iam" and d.startswith("iam"))]
    if replace:
        st.warning(f"{target} already has {', '.join(replace)}. They are replaced as the run completes. "
                   "Cancelling while projects are still being read leaves the existing data untouched.")
    deep = st.checkbox("Deep topics (reads file paths per commit/MR; slower)", value=True, disabled=running or only == "iam",
                       help="Needed for topic leaders and graph topics to match earlier months. November was collected this way.")
    confirm = st.checkbox("Start now (about an hour for SME)" + (" and replace the existing data" if replace else ""),
                          disabled=running)
    go = st.form_submit_button("▶ Start collection", disabled=running, type="primary")
if go:
    try:
        if not confirm:
            st.error("Tick the confirmation box first.")
        else:
            jobs.start(target, only, deep=deep)
            st.rerun()
    except (RuntimeError, ValueError) as e:
        st.error(str(e))

_poll_job_fragment = st.fragment(run_every="5s" if running else None)(_poll_job)
_poll_job_fragment()

st.subheader("Add a month from existing files")
st.code("python run_monthly.py import --month 2026-12 \\\n"
        "  --sme sme_report.csv --sme-as-of 2026-12-15 \\\n"
        "  --iam-mrs reports/iam/iam_mrs_<date>.csv --iam-grants reports/iam/iam_grants_<date>.csv --iam-as-of <date>", language="bash")

st.subheader("Identity mapping")
if snapshots.has(month, "sme"):
    s = metrics.sme_summary(month)
    n = s.metrics["unmapped_identities"]
    if n:
        st.warning(f"{n} rows in {month} use usernames not listed in identities.toml. They are counted as separate people. "
                   "If one belongs to someone already listed, add it there.")
        if named:
            st.dataframe(s.lists["unmapped"], hide_index=True, width="stretch")
    else:
        st.success("Every username in the SME export is mapped, or is a known bot / outside account.")
st.caption(f"Edit {IDENTITIES_FILE} to add aliases, bots or outside accounts.")
