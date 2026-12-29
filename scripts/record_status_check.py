"""Record a reviewed status check for a promise that is not yet due.

A status check is a reviewer's reading of a first-party progress page (a
construction advisory, a project newsletter). This writes it into a v2
database so the export publishes it from the database:

  - the captured page, saved under the sources directory by its SHA-256
  - one STATUS evidence row that cites a verbatim quote from that page
  - a new verdict row with the reviewer's reason (the verdict itself is unchanged)
  - a new outcome_basis row that names the page it relied on
  - a deadline_basis row when the source gives only a year

Dry run by default. Pass --apply to write. Running it twice changes nothing.

Review file: a JSON list of objects with promise_id, status_url, status_capture,
status_sha256, quote, published_date (or null), captured_at, reason,
outcome_reason, review_id and optional deadline_display.
"""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.evidence import screen_saved_source  # noqa: E402
from src.sources import archive_source, is_verbatim_quote  # noqa: E402

OLD_PHASES = "phase IN ('ORIGIN', 'DELIVERY', 'SURVIVAL')"
NEW_PHASES = "phase IN ('ORIGIN', 'DELIVERY', 'SURVIVAL', 'STATUS')"


def allow_status_phase(db):
    """Rebuild evidence_ledger so its phase check accepts STATUS (older databases)."""
    sql = db.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'evidence_ledger'").fetchone()[0]
    if "'STATUS'" in sql:
        return False
    if OLD_PHASES not in sql:
        raise ValueError("evidence_ledger has an unexpected phase check")
    columns = ", ".join(row[1] for row in db.execute("PRAGMA table_info(evidence_ledger)"))
    created = sql.replace(OLD_PHASES, NEW_PHASES).replace(
        "evidence_ledger", "evidence_ledger_new", 1)
    db.execute(created)
    db.execute(f"INSERT INTO evidence_ledger_new ({columns}) "
               f"SELECT {columns} FROM evidence_ledger")
    db.execute("DROP TABLE evidence_ledger")
    db.execute("ALTER TABLE evidence_ledger_new RENAME TO evidence_ledger")
    return True


def check(db, review):
    """Return the reasons this review cannot be recorded; empty when it can."""
    pid, text = review["promise_id"], review["status_capture"]
    problems = []
    promise = db.execute(
        "SELECT date_deadline FROM promises WHERE promise_id = ?", (pid,)).fetchone()
    if promise is None:
        return [f"{pid}: not in this database"]
    latest = db.execute(
        "SELECT verdict FROM verdicts WHERE promise_id = ? ORDER BY decided_at DESC, "
        "verdict_id DESC LIMIT 1", (pid,)).fetchone()
    if latest is None or latest[0] != "IN_PROGRESS":
        problems.append(f"{pid}: latest verdict is not IN_PROGRESS")
    if hashlib.sha256(text.encode()).hexdigest() != review["status_sha256"]:
        problems.append(f"{pid}: capture does not match its recorded SHA-256")
    if not is_verbatim_quote(review["quote"], text):
        problems.append(f"{pid}: quote is not in the capture")
    display = review.get("deadline_display")
    if display and (promise[0] is None or promise[0][:4] not in display):
        problems.append(f"{pid}: deadline_display does not name the deadline year")
    return problems


def record(db, sources, review):
    """Write one review. Return False when it is already recorded."""
    pid, digest = review["promise_id"], review["status_sha256"]
    if db.execute("SELECT 1 FROM evidence_ledger WHERE promise_id = ? AND phase = 'STATUS' "
                  "AND content_sha256 = ?", (pid, digest)).fetchone():
        return False
    saved = archive_source(Path(sources), pid, review["status_capture"].encode(), ".md")
    failures = screen_saved_source(
        root=sources, promise_id=pid, path=saved["path"], digest=digest,
        quote=review["quote"], url=review["status_url"], source_tier="TIER1_GOV")
    if failures:
        raise ValueError(f"{pid}: status source failed screening: {', '.join(failures)}")
    at, deadline = review["captured_at"], db.execute(
        "SELECT date_deadline FROM promises WHERE promise_id = ?", (pid,)).fetchone()[0]
    evidence_id = db.execute(
        "INSERT INTO evidence_ledger (promise_id, phase, source_tier, url, published_date, "
        "local_source_path, content_sha256, verbatim_quote, quote_verified, "
        "verification_record_json, ingested_at) VALUES (?, 'STATUS', 'TIER1_GOV', ?, ?, ?, ?, "
        "?, 1, ?, ?)",
        (pid, review["status_url"], review["published_date"], saved["path"], digest,
         review["quote"], json.dumps({"review_id": review["review_id"], "captured_at": at}),
         at)).lastrowid
    rows = [
        (evidence_id, "status_check", json.dumps(
            {"review_id": review["review_id"], "result": "in progress, not delivered"})),
        (None, "outcome_basis", json.dumps({
            "deadline": deadline, "open_ended": False, "outcome_rule": "R3",
            "reason": review["outcome_reason"], "relied_on": [review["status_url"]],
            "rules": ["R3"], "verdict": "IN_PROGRESS"}, sort_keys=True)),
    ]
    if review.get("deadline_display"):
        rows.append((None, "deadline_basis", json.dumps(
            {"precision": "year", "display": review["deadline_display"]})))
    db.executemany(
        "INSERT INTO verifications (promise_id, evidence_id, check_type, passed, reason, "
        "checked_at) VALUES (?, ?, ?, 1, ?, ?)",
        [(pid, evidence, kind, reason, at) for evidence, kind, reason in rows])
    db.execute("INSERT INTO verdicts (promise_id, verdict, reason, decided_at) "
               "VALUES (?, 'IN_PROGRESS', ?, ?)", (pid, review["reason"], at))
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--sources", type=Path, help="Default: sources/ beside the database")
    parser.add_argument("--reviews", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    sources = args.sources or args.db.resolve().parent / "sources"
    reviews = json.loads(args.reviews.read_text(encoding="utf-8"))

    with closing(sqlite3.connect(args.db, isolation_level=None)) as db:
        mine = [r for r in reviews if db.execute(
            "SELECT 1 FROM promises WHERE promise_id = ?", (r["promise_id"],)).fetchone()]
        problems = [p for review in mine for p in check(db, review)]
        if problems:
            print("\n".join(problems))
            return 1
        print(f"{len(mine)} of {len(reviews)} reviews belong to {args.db}")
        if not args.apply:
            print("Dry run. Pass --apply to write.")
            return 0
        # Foreign keys stay off while the table is rebuilt, then get checked below.
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("BEGIN IMMEDIATE")
        try:
            rebuilt = allow_status_phase(db)
            written = [r["promise_id"] for r in mine if record(db, sources, r)]
            if (db.execute("PRAGMA foreign_key_check").fetchone()
                    or db.execute("PRAGMA quick_check").fetchall() != [("ok",)]):
                raise ValueError("database failed its checks; nothing written")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        print(f"phase check widened: {rebuilt}. recorded: {written or 'nothing new'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
