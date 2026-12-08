"""Monthly snapshots: data/YYYY-MM/ holds the raw exports and a manifest.

Reports read only from local snapshots (plus local Pulse/SA stores when not yet
imported into a specific month), so any month can be re-opened, compared with
another, and rebuilt offline without calling GitLab.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil

import pandas as pd

from .paths import DATA_DIR

DATASETS = {
    "sme": "sme_report.csv",
    "sme_cache": "sme_cache.json",
    "iam_mrs": "iam_mrs.csv",
    "iam_grants": "iam_grants.csv",
    "pulse_pipelines": "pulse_pipelines.csv",
    "pulse_jobs": "pulse_jobs.csv",
    "pulse_runners": "pulse_runners.csv",
    "pulse_mrs": "pulse_mrs.csv",
    "pulse_branches": "pulse_branches.csv",
    "pulse_drift": "pulse_protection_drift.csv",
    "sa_findings": "sa_findings.csv",
}
_MONTH = re.compile(r"^\d{4}-\d{2}$")


def snapshot_dir(month: str, data_dir: Path = DATA_DIR) -> Path:
    if not _MONTH.match(month):
        raise ValueError(f"month must look like 2026-12, got {month!r}")
    return data_dir / month


def list_snapshots(data_dir: Path = DATA_DIR) -> list[str]:
    if not data_dir.exists():
        return []
    return sorted(p.name for p in data_dir.iterdir() if p.is_dir() and _MONTH.match(p.name))


def manifest(month: str, data_dir: Path = DATA_DIR) -> dict:
    f = snapshot_dir(month, data_dir) / "manifest.json"
    return json.loads(f.read_text()) if f.exists() else {"month": month, "datasets": {}}


def version(month: str, data_dir: Path = DATA_DIR) -> float:
    """Changes whenever the snapshot or its SME cache is rewritten, so caches keyed on it never go stale."""
    d = snapshot_dir(month, data_dir)
    m_ts = (d / "manifest.json").stat().st_mtime if (d / "manifest.json").exists() else 0.0
    c_ts = (d / "sme_cache.json").stat().st_mtime if (d / "sme_cache.json").exists() else 0.0
    return max(m_ts, c_ts)


def has(month: str, dataset: str, data_dir: Path = DATA_DIR) -> bool:
    return (snapshot_dir(month, data_dir) / DATASETS[dataset]).exists()


def has_sme(month: str, data_dir: Path = DATA_DIR) -> bool:
    return has(month, "sme_cache", data_dir) or has(month, "sme", data_dir)


def read(month: str, dataset: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    return pd.read_csv(snapshot_dir(month, data_dir) / DATASETS[dataset])


def read_json(month: str, dataset: str, data_dir: Path = DATA_DIR) -> dict:
    return json.loads((snapshot_dir(month, data_dir) / DATASETS[dataset]).read_text(encoding="utf-8"))


def import_files(
    month: str,
    files: dict[str, Path],
    as_of: dict[str, str] | None = None,
    note: str = "",
    data_dir: Path = DATA_DIR,
) -> dict:
    """Copy existing exports into a snapshot. `files` maps dataset name -> source path."""
    d = snapshot_dir(month, data_dir)
    d.mkdir(parents=True, exist_ok=True)
    man = manifest(month, data_dir)
    man["month"] = month
    for name, src in files.items():
        if name not in DATASETS:
            raise ValueError(f"unknown dataset {name!r}; expected one of {sorted(DATASETS)}")
        dst = d / DATASETS[name]
        if Path(src).resolve() != dst.resolve():   # collectors may already write into the snapshot
            shutil.copyfile(src, dst)
        man["datasets"][name] = {
            "file": DATASETS[name],
            "source": Path(src).name,
            "as_of": (as_of or {}).get(name, ""),
            "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    if note:
        man["note"] = note
    (d / "manifest.json").write_text(json.dumps(man, indent=2))
    return man


def previous_with(month: str, dataset: str, data_dir: Path = DATA_DIR) -> str | None:
    """Latest snapshot before `month` that holds `dataset` (so a missing SME run doesn't break deltas)."""
    for m in reversed([m for m in list_snapshots(data_dir) if m < month]):
        if dataset == "sme_any":
            if has_sme(m, data_dir):
                return m
        elif has(m, dataset, data_dir):
            return m
    return None
