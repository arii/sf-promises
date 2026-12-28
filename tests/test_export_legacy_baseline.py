import functools
import http.server
import json
import re
import sqlite3
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from scripts.workspace_backup import snapshot
from tests.test_export import _load_exporter_module, _make_history_fixture_db


@pytest.fixture
def legacy_workspace(tmp_path):
    root = tmp_path / "original"
    root.mkdir()
    _make_history_fixture_db(root / "promises.db")
    (root / "sources").mkdir()
    (root / "sources" / "saved.txt").write_text("historical evidence")
    with sqlite3.connect(root / "promises.db") as db:
        db.executescript("""
            CREATE TABLE legacy_refs (id INTEGER PRIMARY KEY, promise_id TEXT REFERENCES promises(promise_id));
            INSERT INTO legacy_refs VALUES (1, 'missing');
        """)
    backup, restored = tmp_path / "backup", tmp_path / "restored"
    snapshot(root, backup, allow_existing_fk_violations=True)
    result = subprocess.run([
        sys.executable, "-m", "scripts.workspace_backup", "restore",
        "--workspace", str(backup), "--destination", str(restored),
        "--allow-existing-fk-violations",
    ], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return restored


def test_export_accepts_recorded_baseline_only_with_opt_in(legacy_workspace, tmp_path):
    root = legacy_workspace
    database = root / "promises.db"
    before = database.read_bytes()
    output = tmp_path / "export"
    command = [sys.executable, "src/export_data.py", "--db", str(database), "--output-dir", str(output)]
    strict = subprocess.run(command, capture_output=True, text=True)
    assert strict.returncode != 0
    assert "foreign key check failed" in strict.stderr
    assert not output.exists()
    result = subprocess.run(command + ["--allow-existing-fk-violations"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "P83" in {row["promise_id"] for row in json.loads((output / "data.json").read_text())["promises"]}
    assert database.read_bytes() == before


@pytest.mark.parametrize("fault", ["new", "different", "no_baseline", "no_manifest", "lost_source", "wrong_database"])
def test_export_baseline_opt_in_fails_closed(legacy_workspace, tmp_path, fault):
    root = legacy_workspace
    database = root / "promises.db"
    if fault in ("new", "different"):
        with sqlite3.connect(database) as db:
            if fault == "new":
                db.execute("INSERT INTO legacy_refs VALUES (2, 'another-missing')")
            else:
                db.execute("UPDATE legacy_refs SET promise_id = 'different-missing'")
    elif fault == "no_baseline":
        manifest = json.loads((root / "backup.json").read_text())
        del manifest["foreign_key_violations"]
        (root / "backup.json").write_text(json.dumps(manifest))
    elif fault == "no_manifest":
        (root / "backup.json").unlink()
    elif fault == "lost_source":
        (root / "sources" / "saved.txt").unlink()
    else:
        database = root / "other.db"
        database.write_bytes((root / "promises.db").read_bytes())
    output = tmp_path / "export"
    result = subprocess.run([
        sys.executable, "src/export_data.py", "--db", str(database),
        "--output-dir", str(output), "--allow-existing-fk-violations",
    ], capture_output=True, text=True)
    assert result.returncode != 0
    expected = "baseline mismatch"
    if fault == "lost_source":
        expected = "manifest mismatch"
    elif fault == "wrong_database":
        expected = "requires a workspace database named promises.db"
    assert expected in result.stderr
    assert not output.exists()


def test_export_opt_in_allows_zero_violations(tmp_path):
    database = tmp_path / "promises.db"
    _make_history_fixture_db(database)
    (tmp_path / "sources").mkdir()
    assert _load_exporter_module().validate_database(database, allow_existing_fk_violations=True) == "legacy"


def test_staged_export_bundles_fonts_referenced_by_css(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    database = root / "promises.db"
    _make_history_fixture_db(database)
    before = database.read_bytes()
    output = tmp_path / "export"
    result = subprocess.run(
        [sys.executable, "src/export_data.py", "--db", str(database), "--output-dir", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    css = (output / "styles.css").read_text()
    urls = re.findall(r"url\(['\"]?(fonts/[^'\")]+)['\"]?\)", css)
    assert urls
    repo_docs = Path(__file__).resolve().parents[1] / "docs"
    for url in urls:
        staged = output / url
        assert staged.is_file(), url
        assert staged.read_bytes() == (repo_docs / url).read_bytes(), url
    assert database.read_bytes() == before


class _RangeHandler(http.server.SimpleHTTPRequestHandler):
    """Minimal byte-range support: stdlib SimpleHTTPRequestHandler has none.

    Same pattern the docs/map README recommends for local preview: serve the
    staged directory with a server that answers Range, so PMTiles and other
    ranged assets load exactly as on Pages.
    """

    def do_GET(self):
        rng = self.headers.get("Range")
        if not rng or not rng.startswith("bytes="):
            super().do_GET()
            return
        path = self.translate_path(self.path.split("?", 1)[0])
        if not Path(path).is_file():
            self.send_error(404)
            return
        size = Path(path).stat().st_size
        start, _, end = rng[len("bytes="):].partition("-")
        try:
            first = int(start) if start else 0
            last = int(end) if end else size - 1
        except ValueError:
            self.send_error(416)
            return
        if first >= size:
            self.send_error(416)
            return
        last = min(last, size - 1)
        with open(path, "rb") as handle:
            handle.seek(first)
            data = handle.read(last - first + 1)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def test_staged_story_cards_match_drawer_counts(tmp_path):
    # Cards and drawer must both show verdict-relative counts (#140).
    root = tmp_path / "ws"
    root.mkdir()
    database = root / "promises.db"
    _make_history_fixture_db(database)
    output = tmp_path / "export"
    result = subprocess.run(
        [sys.executable, "src/export_data.py", "--db", str(database), "--output-dir", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    staged = json.loads((output / "data.json").read_text())
    by_id = {item["promise_id"]: item for item in staged["promises"]}
    cards = re.findall(
        r'data-story-pid="([A-Z0-9-]+)"[\s\S]{0,4000}?evidence: (\d+) for, (\d+) against',
        (output / "index.html").read_text())
    assert cards, "expected at least one staged story card"
    for pid, sup, con in cards:
        record = by_id[pid]
        assert int(sup) == record["verdict_supporting_evidence_count"], pid
        assert int(con) == record["verdict_contradicting_evidence_count"], pid
    # Committed page agrees with committed data for every featured card.
    repo_docs = Path(__file__).resolve().parents[1] / "docs"
    live = json.loads((repo_docs / "data.json").read_text())
    live_by_id = {item["promise_id"]: item for item in live["promises"]}
    live_cards = re.findall(
        r'data-story-pid="([A-Z0-9-]+)"[\s\S]{0,4000}?evidence: (\d+) for, (\d+) against',
        (repo_docs / "index.html").read_text())
    assert live_cards
    for pid, sup, con in live_cards:
        record = live_by_id[pid]
        assert int(sup) == record["verdict_supporting_evidence_count"], pid
        assert int(con) == record["verdict_contradicting_evidence_count"], pid


def test_showcase_verdicts_agree_with_registry(tmp_path):
    # #144: showcase verdicts are registry copies, never hand-maintained.
    repo_docs = Path(__file__).resolve().parents[1] / "docs"
    live = json.loads((repo_docs / "data.json").read_text())
    registry = {item["promise_id"]: item["verdict"] for item in live["promises"]}
    for entry in live["sf_showcase"]:
        assert entry["verdict"] == registry[entry["promise_id"]], entry["promise_id"]
    # A staged export derives them from its own registry too.
    database = tmp_path / "legacy.db"
    _make_history_fixture_db(database)
    output = tmp_path / "export"
    result = subprocess.run(
        [sys.executable, "src/export_data.py", "--db", str(database), "--output-dir", str(output)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    staged = json.loads((output / "data.json").read_text())
    staged_registry = {item["promise_id"]: item["verdict"] for item in staged["promises"]}
    for entry in staged["sf_showcase"]:
        if entry["promise_id"] in staged_registry:
            assert entry["verdict"] == staged_registry[entry["promise_id"]], entry["promise_id"]


def test_p04_outcome_addresses_its_quote_claims():
    # #139: the outcome must speak to the sold-out and attendance claims,
    # in both the exporter map and the committed snapshot.
    repo = Path(__file__).resolve().parents[1]
    exporter = _load_exporter_module()
    mapped = exporter.PROMISE_FACTUAL_OUTCOMES["P04"].lower()
    assert "sold out" in mapped and "attendance" in mapped
    live = json.loads((repo / "docs" / "data.json").read_text())
    record = next(item for item in live["promises"] if item["promise_id"] == "P04")
    committed = record["factual_outcome"].lower()
    assert "sold out" in committed and "attendance" in committed


def test_p02_p41_images_match_exporter_map_and_are_not_the_dead_hotlinks():
    # #146: the old sf.gov/sfmta hotlinks return 404. The exporter map and
    # the committed snapshot must agree on the working replacements.
    repo = Path(__file__).resolve().parents[1]
    exporter = _load_exporter_module()
    live = json.loads((repo / "docs" / "data.json").read_text())
    dead = ("crisis-stabilization-center-822-geary.jpg", "Central_Subway_Union_Square_Station.jpg")
    for pid in ("P02", "P41"):
        mapped = exporter.PROMISE_IMAGES[pid]
        record = next(item for item in live["promises"] if item["promise_id"] == pid)
        assert record["image_url"] == mapped["image_url"]
        assert record["media_image_url"] == mapped["image_url"]
        assert record["media_caption"] == mapped["caption"]
        assert not any(part in record["image_url"] for part in dead)


def test_corrected_dates_and_outcomes_match_exporter_maps():
    # #158: "Said" dates and outcomes that contradicted their cited source.
    # The exporter maps and the committed snapshot must agree, so the next
    # export cannot restore the old values from the database.
    repo = Path(__file__).resolve().parents[1]
    exporter = _load_exporter_module()
    live = json.loads((repo / "docs" / "data.json").read_text())
    records = {item["promise_id"]: item for item in live["promises"]}
    for pid, said in exporter.PROMISED_DATE_CORRECTIONS.items():
        assert records[pid]["promised_date"] == records[pid]["promise_made_date"] == said
    assert live["p02"]["promised_date"] == records["P02"]["promised_date"] == "2025-04-24"
    for pid, outcome in exporter.PROMISE_FACTUAL_OUTCOMES.items():
        if pid in records:
            assert records[pid]["factual_outcome"] == outcome, pid


def test_staged_footer_matches_staged_metadata(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    database = root / "promises.db"
    _make_history_fixture_db(database)
    output = tmp_path / "export"
    result = subprocess.run(
        [sys.executable, "src/export_data.py", "--db", str(database), "--output-dir", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    staged = json.loads((output / "data.json").read_text())
    footer = re.search(
        r'<div class="footer-line footer-line-date[^"]*">(.*?)</div>',
        (output / "index.html").read_text(), re.DOTALL)
    assert footer is not None
    assert footer.group(1).strip() == f"Data updated {staged['metadata']['last_updated']}"
    # The committed page must agree with the committed snapshot, so
    # search engines and no-JS readers see a date the data supports.
    repo_docs = Path(__file__).resolve().parents[1] / "docs"
    live_data = json.loads((repo_docs / "data.json").read_text())
    live_footer = re.search(
        r'<div class="footer-line footer-line-date[^"]*">(.*?)</div>',
        (repo_docs / "index.html").read_text(), re.DOTALL)
    assert live_footer is not None
    assert live_footer.group(1).strip() == f"Data updated {live_data['metadata']['last_updated']}"


@pytest.mark.allow_network
def test_staged_export_bundles_local_map_media_and_icons(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    database = root / "promises.db"
    _make_history_fixture_db(database)
    output = tmp_path / "export"
    result = subprocess.run(
        [sys.executable, "src/export_data.py", "--db", str(database), "--output-dir", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    repo_docs = Path(__file__).resolve().parents[1] / "docs"
    expected = [
        "map/sf-z14.pmtiles",
        "map/vendor/maplibre-gl.js",
        "media/manifest.json",
        "favicon.svg",
        "favicon.ico",
    ]
    for name in expected:
        staged = output / name
        assert staged.is_file(), name
        assert staged.read_bytes() == (repo_docs / name).read_bytes(), name
    handler = functools.partial(_RangeHandler, directory=str(output))
    server = http.server.ThreadingHTTPServer(("localhost", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://localhost:{server.server_port}"
        partial = urllib.request.Request(
            base + "/map/sf-z14.pmtiles", headers={"Range": "bytes=0-99"})
        with urllib.request.urlopen(partial) as response:
            assert response.status == 206
            assert response.headers["Content-Range"].startswith("bytes 0-99/")
            assert len(response.read()) == 100
        for name in ("media/manifest.json", "favicon.svg"):
            with urllib.request.urlopen(base + "/" + name) as response:
                assert response.status == 200
                assert response.read() == (repo_docs / name).read_bytes()
    finally:
        server.shutdown()
        thread.join()
