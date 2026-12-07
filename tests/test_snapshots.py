import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gitlab_web import snapshots  # noqa: E402


def test_import_copies_and_records(tmp_path):
    src = tmp_path / "x.csv"; src.write_text("a\n1\n")
    snapshots.import_files("2030-01", {"sme": src}, as_of={"sme": "2030-01-05"}, data_dir=tmp_path / "data")
    assert snapshots.has("2030-01", "sme", tmp_path / "data")
    assert snapshots.manifest("2030-01", tmp_path / "data")["datasets"]["sme"]["as_of"] == "2030-01-05"


def test_import_of_a_file_already_in_the_snapshot_does_not_crash(tmp_path):
    d = tmp_path / "data" / "2030-02"; d.mkdir(parents=True)
    f = d / "sme_report.csv"; f.write_text("a\n1\n")
    snapshots.import_files("2030-02", {"sme": f}, data_dir=tmp_path / "data")
    assert f.read_text() == "a\n1\n"


def test_previous_with_skips_months_missing_the_dataset(tmp_path):
    dd = tmp_path / "data"
    f = tmp_path / "x.csv"; f.write_text("a\n1\n")
    snapshots.import_files("2030-01", {"sme": f}, data_dir=dd)
    snapshots.import_files("2030-02", {"iam_mrs": f}, data_dir=dd)
    assert snapshots.previous_with("2030-03", "sme", dd) == "2030-01"
