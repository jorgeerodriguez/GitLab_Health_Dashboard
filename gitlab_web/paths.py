from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
IDENTITIES_FILE = DATA_DIR / "identities.toml"
IAM_DASHBOARD_HTML = ROOT / "reports" / "iam" / "iam_dashboard.html"
IAM_PROPOSAL_HTML = ROOT / "reports" / "iam" / "gcp_iam_self_service_proposal.html"
PORT = 5003
