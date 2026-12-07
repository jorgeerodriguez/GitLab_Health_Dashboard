"""Monthly snapshots: data/YYYY-MM/ holds the raw exports and a manifest.

Reports read only from snapshots, so a month can be re-opened, compared with
another, and rebuilt later without calling GitLab.
"""

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .paths import DATA_DIR

DATASETS = {
    "sme": "sme_report.csv",
    "iam_mrs": "iam_mrs.csv",
    "iam_grants": "iam_grants.csv",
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
    """Changes whenever the snapshot is rewritten, so caches keyed on it never go stale."""
    f = snapshot_dir(month, data_dir) / "manifest.json"
    return f.stat().st_mtime if f.exists() else 0.0


def has(month: str, dataset: str, data_dir: Path = DATA_DIR) -> bool:
    return (snapshot_dir(month, data_dir) / DATASETS[dataset]).exists()


def read(month: str, dataset: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    return pd.read_csv(snapshot_dir(month, data_dir) / DATASETS[dataset])


def import_files(month: str, files: dict[str, Path], as_of: dict[str, str] | None = None,
                 note: str = "", data_dir: Path = DATA_DIR) -> dict:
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
            "file": DATASETS[name], "source": Path(src).name,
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
        if has(m, dataset, data_dir):
            return m
    return None
