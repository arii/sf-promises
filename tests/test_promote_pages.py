"""The release flow rejects review-only snapshots and accepts staged Pages artifacts.

Uses a real v2 review export (disposable database, isolated scratch
directory — never the repository) for the reject path and a real legacy
fixture export for the accept path. The live file under test is always a
temporary copy, never docs/data.json.
"""
import json
import subprocess
import sys
from pathlib import Path

from tests.test_export import _make_history_fixture_db


def _promote(staged, live):
    return subprocess.run(
        [sys.executable, "scripts/promote_pages.py",
         "--staged", str(staged), "--live", str(live)],
        capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1],
    )


def test_review_snapshot_is_rejected_and_live_untouched(tmp_path):
    review_db = tmp_path / "review.sqlite"
    result = subprocess.run(
        [sys.executable, "-m", "src.database", str(review_db)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    staged = tmp_path / "staged"
    result = subprocess.run(
        [sys.executable, "src/export_data.py", "--db", str(review_db),
         "--output-dir", str(staged)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    staged_data = staged / "data.json"
    assert json.loads(staged_data.read_text())["snapshot_kind"] == "candidate_not_published"
    live = tmp_path / "data.json"
    before = {"database_status": {}, "metadata": {}, "promises": [{"promise_id": "LIVE"}]}
    live.write_text(json.dumps(before))
    result = _promote(staged_data, live)
    assert result.returncode != 0
    assert "review-only" in result.stderr
    assert json.loads(live.read_text()) == before


def test_staged_pages_artifact_promotes_with_rollback(tmp_path):
    database = tmp_path / "legacy.db"
    _make_history_fixture_db(database)
    staged = tmp_path / "export"
    result = subprocess.run(
        [sys.executable, "src/export_data.py", "--db", str(database),
         "--output-dir", str(staged)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    live = tmp_path / "data.json"
    first = {"database_status": {}, "metadata": {}, "promises": [{"promise_id": "LIVE"}]}
    live.write_text(json.dumps(first))
    result = _promote(staged / "data.json", live)
    assert result.returncode == 0, result.stderr
    assert json.loads(live.read_text())["promises"] == json.loads((staged / "data.json").read_text())["promises"]
    backup = tmp_path / "data.json.prev"
    assert json.loads(backup.read_text()) == first
    # Rollback restores the previous snapshot.
    backup.replace(live)
    assert json.loads(live.read_text()) == first
