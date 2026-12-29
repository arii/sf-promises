import copy
import hashlib
import json
import sqlite3

from scripts.record_status_check import OLD_PHASES, main
from src.site_merge import merge_v2
from tests.test_export_v2_merge import ROOT, make_v2

CAPTURE = "Construction update. Crews are pouring the library foundation this month."
REVIEW = {
    "promise_id": "P901", "status_url": "https://www.sf.gov/library-construction-updates",
    "status_capture": CAPTURE, "status_sha256": hashlib.sha256(CAPTURE.encode()).hexdigest(),
    "quote": "Crews are pouring the library foundation this month.", "published_date": None,
    "captured_at": "2024-07-01T00:00:00+00:00",
    "reason": "The city page reports foundation work underway. In progress, not delivered.",
    "outcome_reason": "Future deadline plus fresh construction evidence; not delivered.",
    "review_id": "REVIEW-1", "deadline_display": "2025",
}


def setup(tmp_path, review=REVIEW, *, old_schema=False):
    db_path, sources = make_v2(tmp_path, [{"pid": "P901", "deadline": "2025-12-31"}])
    if old_schema:
        # A database created before STATUS existed, as the shared ones were.
        with sqlite3.connect(db_path) as db:
            db.execute("PRAGMA writable_schema = ON")
            db.execute("UPDATE sqlite_master SET sql = replace(sql, ?, ?) "
                       "WHERE name = 'evidence_ledger'",
                       (OLD_PHASES.replace(")", ", 'STATUS')"), OLD_PHASES))
    reviews = tmp_path / "reviews.json"
    reviews.write_text(json.dumps([review, {**review, "promise_id": "ELSEWHERE"}]))
    return db_path, sources, ["--db", str(db_path), "--reviews", str(reviews)]


def dump(db_path):
    with sqlite3.connect(db_path) as db:
        return list(db.iterdump())


def test_dry_run_writes_nothing(tmp_path):
    db_path, sources, args = setup(tmp_path)
    before, files = dump(db_path), sorted(sources.rglob("*"))
    assert main(args) == 0
    assert dump(db_path) == before and sorted(sources.rglob("*")) == files


def test_apply_publishes_the_review_from_the_database(tmp_path):
    db_path, sources, args = setup(tmp_path, old_schema=True)
    assert main(args + ["--apply"]) == 0
    once = dump(db_path)
    assert main(args + ["--apply"]) == 0
    assert dump(db_path) == once

    payload = copy.deepcopy(json.loads((ROOT / "docs" / "data.json").read_text()))
    report = merge_v2(payload, [(db_path, sources)])
    record = payload["promises"][-1]
    assert report["added"] and not report["rejected"]
    assert record["verdict"] == "in_progress" and record["verdict_reason"] == REVIEW["reason"]
    assert (record["due_date_precision"], record["due_date_display"]) == ("year", "2025")
    assert record["outcome_basis"]["relied_on"] == [REVIEW["status_url"]]
    status = record["evidence"][-1]
    assert (status["phase"], status["quote"], status["source_hash"]) == (
        "STATUS", REVIEW["quote"], REVIEW["status_sha256"])
    assert [h["reason"] for h in record["verdict_history"]] == [
        "construction underway", REVIEW["reason"]]


def test_quote_missing_from_the_capture_is_refused(tmp_path):
    db_path, _, args = setup(tmp_path, {**REVIEW, "quote": "The library is open."})
    before = dump(db_path)
    assert main(args + ["--apply"]) == 1
    assert dump(db_path) == before
