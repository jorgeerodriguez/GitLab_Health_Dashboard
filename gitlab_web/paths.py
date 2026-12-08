from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
STORE_DIR = DATA_DIR / "store"
IDENTITIES_FILE = DATA_DIR / "identities.toml"
IDENTITIES_EXAMPLE_FILE = DATA_DIR / "identities.example.toml"

REPORTS_DIR = ROOT / "reports"
PULSE_HISTORY_DIR = REPORTS_DIR / "history"
IAM_DASHBOARD_HTML = REPORTS_DIR / "iam" / "iam_dashboard.html"
IAM_PROPOSAL_HTML = REPORTS_DIR / "iam" / "gcp_iam_self_service_proposal.html"

SA_DIR = ROOT / "sa_inventory"
SA_FINDINGS_CSV = SA_DIR / "findings.csv"
SA_SUMMARY_CSV = SA_DIR / "identities_summary.csv"
SA_PRESETS_JSON = SA_DIR / "team_filter_presets.json"

PORT = 5003
