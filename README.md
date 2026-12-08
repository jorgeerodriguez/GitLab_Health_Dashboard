# GitLab Health & Engineering Intelligence

A local-first engineering health, security governance, and organizational resilience platform for GitLab groups. It collects **CI/CD & repository hygiene**, **contributor expertise & bus-factor risk**, **GCP IAM change governance**, and **non-human identity / credential exposures** into reproducible monthly snapshots—powering a unified **Streamlit portal (`:5003`)**, a cross-domain **Knowledge Graph**, and self-contained **HTML / PDF-printable executive reports**.

---

## Architecture & Domains

```mermaid
flowchart LR
    GL["GitLab SaaS API (GraphQL + REST v4)"]
    GL --> SME["Gitlab_SME_List.py (GraphQL + Incremental Seed Cache)"]
    GL --> IAM["GitLab_IAM_Report.py (Diff + HCL2/YAML Blob Parser)"]
    GL --> PULSE["GitLab_Pulse.py (Pipelines, Flaky Jobs, Runners, Branch Drift)"]
    GL --> SA["GitLab_Service_Accounts.py (Tokens, Deploy Keys, Cloud SA Keys)"]

    SME --> SNAP["data/YYYY-MM/ Monthly Snapshot + data/identities.toml"]
    IAM --> SNAP
    PULSE --> SNAP
    SA --> SNAP

    SNAP --> PORTAL["Unified Streamlit Portal (http://localhost:5003)"]
    SNAP --> KG["Cross-Domain Knowledge Graph (Parquet)"]
    SNAP --> REP["Executive Reports (Inline-SVG HTML + Print-to-PDF + Markdown Digest)"]
```

| Domain | Collector | What It Measures |
|---|---|---|
| **Contributors, Ownership & Skills (`SME`)** | `Gitlab_SME_List.py` | Decayed expertise across commits, merged MRs, approvals, substantive review comments, closed issues, and `CODEOWNERS`; CHAOSS Bus Factor (50% threshold) & single-owner repos (≥70%); Review Gini concentration; K-Means skill archetypes. |
| **CI/CD & Repo Hygiene (`CICD` / Pulse)** | `GitLab_Pulse.py` (`gitlab_pulse/`) | Pipeline success rates, duration & queue-time p90s, CI stage failure Pareto, flaky-job retry detection, self-managed runner health, stale/blocked open MRs, stale branches, and default-branch / MR approval policy drift. |
| **GCP IAM Governance (`IAM`)** | `GitLab_IAM_Report.py` | Terragrunt/Terraform & YAML IAM bindings added/removed per MR, risk tiers (`high`/`medium`/`low`), prod self-merge rates, lead-time SLAs, direct `user:` bindings, Jira traceability, and OPA/Rego self-service candidates. |
| **Service Accounts & Credentials (`SA`)** | `GitLab_Service_Accounts.py` | Project/group/instance bot accounts, access tokens (with ≤30d expiration alerts & non-expiring flags), deploy keys, unmasked credential CI variables, and committed GCP SA JSON keys or AWS access keys. |
| **Knowledge Graph** | `gitlab_web/graph.py` | Connects people, projects, topics, Jira tickets, IAM MRs, cloud principals, and GCP roles across all repos—answering *"if someone leaves"*, peer-review cliques, cross-repo ticket chains, and multi-repo admin reach. |

---

## Quickstart

### 1. Install Dependencies & Configure Credentials

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
cp data/identities.example.toml data/identities.toml
```

Edit `.env` with your GitLab Personal Access Token:

```ini
GITLAB_URL=https://gitlab.com
GITLAB_TOKEN=glpat-your-personal-access-token
GITLAB_GROUP=audacy-inc
GITLAB_INCLUDE_SHARED_RUNNERS=false
```

#### Token Scopes & Group Roles

| Feature | Token Scope | Minimum GitLab Role | Notes |
|---|---|---|---|
| **SME, IAM & Pipelines** | `read_api` | **Developer**+ | Reads MRs, approvals, notes, commits, pipelines, and jobs. |
| **CODEOWNERS, IAM Blob Fallback & SA Repo Scan** | `read_repository` | **Developer**+ | Needed to read `CODEOWNERS`, base/head `.hcl`/`.tf` blobs, and repo archives (unless `--sa-no-code-scan` is passed). |
| **On-Prem Runner Fleet & Access Token Inventory** | `read_api` | **Maintainer**+ | `project.runners.list()` and `project.access_tokens.list()` require Maintainer+ on each project; non-Maintainer projects are skipped cleanly without retries. |

### 2. Collect or Import a Monthly Snapshot

```bash
# Standard monthly collection (SME + GCP IAM, incremental delta mode)
.venv/bin/python run_monthly.py collect --month 2026-12

# Collect all 4 domains (SME + IAM + CI/CD Pulse + Service Accounts) and write HTML/Markdown reports
.venv/bin/python run_monthly.py collect --month 2026-12 --collectors sme,iam,pulse,sa --export-reports

# Preview exact commands without calling GitLab
.venv/bin/python run_monthly.py collect --month 2026-12 --collectors sme,iam,pulse,sa --dry-run

# Import pre-existing exports into a snapshot
.venv/bin/python run_monthly.py import --month 2026-12 \
    --sme sme_report.csv --sme-cache sme_cache.json \
    --iam-mrs reports/iam/iam_mrs_2026-12-08.csv --iam-grants reports/iam/iam_grants_2026-12-08.csv \
    --pulse-dir reports --sa-findings sa_inventory/findings.csv
```

### 3. Launch the Unified Streamlit Portal

```bash
.venv/bin/python launch_web_analysis.py          # Opens http://localhost:5003
.venv/bin/python launch_web_analysis.py --no-open
```

The portal runs **100% offline** against `data/<YYYY-MM>/` snapshots (with automatic local fallback to `reports/` and `sa_inventory/` when viewing months where Pulse or SA wasn't archived separately).

---

## Unified Streamlit Portal (`http://localhost:5003`)

Navigation is organized via `st.navigation` into four sections, with state synced to URL query parameters (`?month=2026-12&view=team&subgroup=devops`):

1. **Overview → Executive Summary**: Unified KPI cards across SME, CI/CD, IAM, and Service Accounts with inline Plotly sparklines, **Flow vs. Posture** KPI tags, 12-month delivery & privilege trajectories, **Wins vs. Carryover** remediation counters, severity-filtered findings, and 1-click HTML / Markdown exports.
2. **Engineering & Delivery → CI/CD & Repo Hygiene**: Multi-snapshot pipeline reliability history, Duration vs. Success Rate scatter, CI Stage Failure Pareto & flaky-job retries, on-prem runner queue health, stale/blocked open MRs, and default-branch/approval policy drift.
3. **Engineering & Delivery → Contributors & Skills**: Repository Ownership Risk Quadrant (separating urgent active single-owner repos from dormant archive candidates), CHAOSS Lorenz curves & Gini concentration, K-Means Skill Archetype heatmaps, topic bus factors, and (in Named view) contributor workload scorecards.
4. **Security & Governance → GCP IAM Changes**: Interactive Plotly Sankey (`Principal Type → Risk Tier → Environment`), monthly `+Added` vs. `-Removed` net privilege delta, lead-time boxplots by environment & self-merge mode, OPA/Rego self-service candidates, high-risk/`user:` grant triage, and the embedded Self-Service IAM Proposal.
5. **Security & Governance → Service Accounts & Keys**: XSS-safe filterable explorer with saved team presets (`sa_inventory/team_filter_presets.json`), severity breakdown by identity type, ≤30-day token-expiration rotation queue, non-expiring token audit, and unmasked credential CI variable list.
6. **Intelligence & Ops → Knowledge Graph**: Interactive zoomable Plotly network explorer, Reviewer × Author concentration heatmap, *"If someone leaves"* succession simulator, cross-repo Jira ticket chains, high-risk IAM reach, shortest-path entity finder, and month-over-month graph topology diff.
7. **Intelligence & Ops → Snapshots & Admin**: Dataset manifest matrix, detached background multi-collector runner (survives browser reloads), and an **in-app Identity Mapping Editor** with fuzzy-match suggestions to curate `data/identities.toml` without hand-editing TOML.

### Privacy & Audience Modes (`Team` vs. `Named`)

- **Team view (default)**: Strips individual names, usernames, and personal email handles in Python *before* passing DataFrames or HTML to the browser—protecting privacy during team screen-shares and in `*_team.html` / `*_team.md` exports.
- **Named view (leadership)**: Unlocks maintainer names, succession candidates, contributor workload balance, and the Identity Mapping editor. Framed around **bus-factor resilience and review load sustainability** rather than individual stack-ranking.

---

## Executive Reports & CLI Exports

Generate standalone HTML (`Team` and `Named` editions) and Slack/Markdown digests from the portal's **Executive Summary** page or directly from the CLI:

```bash
# Org-wide executive reports -> reports/executive/
.venv/bin/python run_monthly.py report --month 2026-12

# Subgroup-scoped report pack
.venv/bin/python run_monthly.py report --month 2026-12 --subgroup devops
```

Each HTML report embeds **inline vector SVG sparklines and multi-month charts** (zero external JS/CDN dependencies) plus `@media print` CSS and a **🖨 Print / Save as PDF** button for crisp browser PDF export.

---

## Standalone Collectors & Advanced Flags

Every collector can also be invoked directly for ad-hoc exploration:

```bash
# 1. SME & Contributor Expertise (GraphQL + 8 workers + incremental seed cache)
.venv/bin/python Gitlab_SME_List.py collect --group audacy-inc/devops --since-days 365 --workers 8 \
    --deep --seed-cache data/2026-11/sme_cache.json --cache data/2026-12/sme_cache.json
.venv/bin/python Gitlab_SME_List.py sme --cache data/2026-12/sme_cache.json --topic terraform --top 5

# 2. GCP IAM Diff & HCL2/YAML Semantic Parser (rolling 365d window)
.venv/bin/python GitLab_IAM_Report.py --groups audacy-inc/gcp --since 2026-01-01
.venv/bin/python GitLab_IAM_Report.py --dashboard-only

# 3. CI/CD & Repo Hygiene (writes reports/*.csv, reports/history/*.parquet, reports/dashboard.html)
.venv/bin/python GitLab_Pulse.py

# 4. Non-Human Identity & Secret Exposure Inventory
.venv/bin/python GitLab_Service_Accounts.py --group audacy-inc --out ./sa_inventory --workers 8
```

---

## Key Methodological Notes

- **Full `sme_cache.json` vs. Legacy Top-5 CSV**: By default, `gitlab_web/sme.py` computes SME metrics directly from `sme_cache.json`, merging aliases in `data/identities.toml` *before* scoring and deduplicating multiple `CODEOWNERS` rules to once per `(person, project)`. You can switch to **Top-5 CSV (legacy baseline)** under *Sidebar → Advanced settings* to compare against the original November 2026 Top-5 floor.
- **Flow vs. Posture KPIs**: **Flow** KPIs measure activity strictly inside the snapshot period (e.g., *IAM MRs in snapshot month*, *Unhealthy repos in last 7d*, *Tokens expiring ≤30d*), avoiding cumulative YTD distortion; **Posture** KPIs measure structural risk at snapshot time (*Single-owner repos*, *Branch policy drift*, *Critical SA exposures*).
- **IAM Semantic Blob Fallback**: When a unified diff hunk omits the surrounding role or member block (`(outside diff context)` or `too_large`), `GitLab_IAM_Report.py` fetches the file at `base_sha` and `head_sha` (cached by SHA) and diffs parsed HCL2/YAML bindings, resolving file-local `locals {}`.

---

## Testing

```bash
.venv/bin/python -m pytest tests
```

The test suite verifies snapshot management, detached background job orchestration, knowledge-graph queries, exact reproduction of the published `2026-11-15` SME baseline, non-retryable HTTP status fast-fail, HCL2/YAML IAM binding extraction, `CODEOWNERS` deduplication, and **zero-PII leakage** across Team-view exports.
