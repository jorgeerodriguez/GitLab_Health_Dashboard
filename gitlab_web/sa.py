"""Service Account, Access Token, Deploy Key, and Credential Exposure analytics."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re

import pandas as pd

from . import snapshots
from .paths import DATA_DIR, SA_FINDINGS_CSV, SA_PRESETS_JSON

SEVERITY_ORDER = ["critical", "high", "warn", "info"]
SEVERITY_RANK = {"critical": 4, "high": 3, "warn": 2, "info": 1}
_HUMAN_EMAIL_RE = re.compile(r"^([a-z0-9._%+-]+)@([a-z0-9.-]+\.[a-z]{2,})$", re.I)


@dataclass
class SaSummary:
    available: bool
    source_kind: str        # "snapshot" | "inventory_latest" | "none"
    as_of: str
    findings: pd.DataFrame = field(default_factory=pd.DataFrame)
    expiring_tokens: pd.DataFrame = field(default_factory=pd.DataFrame)
    by_type: pd.DataFrame = field(default_factory=pd.DataFrame)
    by_root: pd.DataFrame = field(default_factory=pd.DataFrame)
    metrics: dict = field(default_factory=dict)


def _subgroup_of(scope_path: object) -> str:
    s = str(scope_path or "").removeprefix("audacy-inc/")
    if not s or s == "instance":
        return "instance"
    parts = s.split("/")
    return "/".join(parts[:2]) if len(parts) >= 3 else parts[0]


def _parse_details(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except json.JSONDecodeError:
        return {}


def mask_identity_for_team(identity: object, identity_type: object = "") -> str:
    """Redact personal email handles in Team view while keeping service account & token names clear."""
    s = str(identity or "")
    it = str(identity_type or "")
    if "gserviceaccount.com" in s.lower() or it in {
        "gcp_service_account", "gcp_default_service_account", "gke_workload_identity",
        "k8s_service_account", "k8s_service_account_ref", "tf_google_service_account",
        "credential_ci_variable", "project_access_token", "group_access_token", "deploy_token", "deploy_key",
    }:
        return s
    cleaned = s.removeprefix("user:")
    m = _HUMAN_EMAIL_RE.match(cleaned)
    if m:
        local, domain = m.group(1), m.group(2)
        prefix = "user:" if s.startswith("user:") else ""
        return f"{prefix}{local[:1]}***@{domain}"
    return s


def load_presets(presets_path: Path = SA_PRESETS_JSON) -> dict[str, dict]:
    if not presets_path.exists():
        return {}
    try:
        data = json.loads(presets_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def save_presets(presets: dict[str, dict], presets_path: Path = SA_PRESETS_JSON) -> None:
    presets_path.parent.mkdir(parents=True, exist_ok=True)
    presets_path.write_text(json.dumps(presets, indent=2, sort_keys=True), encoding="utf-8")


def summarize(
    month: str,
    subgroup: str | None = None,
    data_dir: Path = DATA_DIR,
    fallback_csv: Path = SA_FINDINGS_CSV,
) -> SaSummary:
    if snapshots.has(month, "sa_findings", data_dir):
        source_kind = "snapshot"
        src_path = snapshots.snapshot_dir(month, data_dir) / snapshots.DATASETS["sa_findings"]
        man_ds = snapshots.manifest(month, data_dir).get("datasets", {}).get("sa_findings", {})
        as_of = man_ds.get("as_of") or datetime.fromtimestamp(src_path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d")
    elif fallback_csv.exists():
        source_kind = "inventory_latest"
        src_path = fallback_csv
        as_of = datetime.fromtimestamp(src_path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d")
    else:
        return SaSummary(available=False, source_kind="none", as_of="")

    try:
        df = pd.read_csv(src_path)
    except Exception:
        return SaSummary(available=False, source_kind="none", as_of="")

    required = {"category", "identity_type", "identity", "scope", "scope_path", "location", "severity", "web_url"}
    if df.empty or not required.issubset(df.columns):
        return SaSummary(available=False, source_kind="none", as_of=as_of)

    df = df.copy()
    for col in required:
        df[col] = df[col].fillna("").astype(str)
    df["severity"] = df["severity"].str.lower()
    df["severity_rank"] = df["severity"].map(lambda s: SEVERITY_RANK.get(s, 0))
    df["scope_path_root"] = df["scope_path"].str.split("/").str[:2].str.join("/")
    df["subgroup"] = df["scope_path"].map(_subgroup_of)

    if subgroup:
        df = df[df["subgroup"] == subgroup].copy()

    # Parse structured token/variable details
    parsed = df["details"].map(_parse_details) if "details" in df.columns else pd.Series([{}] * len(df), index=df.index)
    df["expires_at"] = parsed.map(lambda d: str(d.get("expires_at") or ""))
    df["expires_dt"] = pd.to_datetime(df["expires_at"], utc=True, errors="coerce")
    df["masked"] = parsed.map(lambda d: d.get("masked"))
    df["active"] = parsed.map(lambda d: d.get("active", True) is not False and not d.get("revoked", False))

    ref_dt = pd.to_datetime(as_of, utc=True, errors="coerce")
    if pd.isna(ref_dt):
        ref_dt = pd.Timestamp.now(tz="UTC")
    df["days_until_expiry"] = ((df["expires_dt"] - ref_dt).dt.total_seconds() / 86400.0).round(0)

    token_types = {"project_access_token", "group_access_token", "bot_personal_access_token", "deploy_token"}
    active_tokens = df[df["identity_type"].isin(token_types) & df["active"]].copy()
    expiring_30d = active_tokens[
        active_tokens["days_until_expiry"].notna()
        & (active_tokens["days_until_expiry"] >= 0)
        & (active_tokens["days_until_expiry"] <= 30)
    ].sort_values("days_until_expiry")
    non_expiring = active_tokens[active_tokens["expires_at"] == ""]
    unmasked_vars = df[(df["identity_type"] == "credential_ci_variable") & (df["masked"] == False)]  # noqa: E712

    by_type = (
        df.groupby(["identity_type", "severity"], as_index=False)
        .size()
        .rename(columns={"size": "findings"})
        .sort_values("findings", ascending=False)
    )
    by_root = (
        df.groupby("scope_path_root", as_index=False)
        .agg(
            findings=("identity", "size"),
            unique_identities=("identity", "nunique"),
            critical_or_high=("severity", lambda s: int(s.isin(["critical", "high"]).sum())),
        )
        .sort_values(["critical_or_high", "findings"], ascending=False)
    )

    crit_n = int((df["severity"] == "critical").sum())
    high_n = int((df["severity"] == "high").sum())
    warn_n = int((df["severity"] == "warn").sum())

    metrics = {
        "total_findings": len(df),
        "unique_identities": int(df["identity"].nunique()),
        "unique_scopes": int(df["scope_path"].nunique()),
        "critical_findings": crit_n,
        "high_findings": high_n,
        "critical_or_high": crit_n + high_n,
        "warn_findings": warn_n,
        "secret_exposures": int((df["category"] == "secret_exposure").sum()),
        "active_tokens": len(active_tokens),
        "expiring_30d_tokens": len(expiring_30d),
        "non_expiring_tokens": len(non_expiring),
        "unmasked_ci_vars": len(unmasked_vars),
    }

    return SaSummary(
        available=True,
        source_kind=source_kind,
        as_of=as_of,
        findings=df,
        expiring_tokens=expiring_30d,
        by_type=by_type,
        by_root=by_root,
        metrics=metrics,
    )
