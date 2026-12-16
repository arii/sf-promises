"""A model-lane timeout blocks only its own record; the batch continues.

Uses the real file-backed AgentLane with timeout_seconds=0 (no responder can
answer in zero seconds, so completion always raises LaneTimeout), the real
sandbox gate and worker, and the real audit_record boundary from run_live.
No provider calls, no mocks: everything runs on fixture files and sqlite.
"""
import asyncio
import hashlib
import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path
import tempfile

from src.agent_lane import AgentLane
from src.run_live import audit_record


QUOTE = "The test department will open five shelters this winter."
URL = "https://www.sf.gov/fixture-page"


def _fixture_source(root, pid):
    pid_dir = Path(root) / pid
    pid_dir.mkdir(parents=True, exist_ok=True)
    text = f"City report\n{QUOTE}\nFurther background details follow.\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    text_path = pid_dir / f"{digest}.md"
    text_path.write_text(text, encoding="utf-8")
    metadata = {
        "path": str(text_path),
        "sha256": digest,
        "url": URL,
        "requested_url": URL,
        "published_at": "2026-01-15",
        "fetched_at": "2026-01-15T12:00:00+00:00",
    }
    meta_digest = hashlib.sha256(
        json.dumps(metadata).encode("utf-8")).hexdigest()
    metadata_path = pid_dir / f"{meta_digest}.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    return {
        "path": str(pid_dir / f"{digest}.md"),
        "sha256": digest,
        "url": URL,
        "requested_url": URL,
        "published_at": "2026-01-15",
        "fetched_at": "2026-01-15T12:00:00+00:00",
        "metadata_path": str(metadata_path),
        "metadata_sha256": meta_digest,
    }


def _research(source):
    phases = {"origin": {"sources": [source]},
              "delivery": {"sources": []},
              "survival": {"sources": []}}
    return {"phases": phases}


class LaneTimeoutBatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_blocks_one_record_and_batch_continues(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lane_root = root / "agent-lane"
            sources = root / "sources"
            staging = root / "staging"
            staging.mkdir()
            database = root / "promises.db"
            conn = sqlite3.connect(database)
            conn.execute("CREATE TABLE verdicts "
                         "(verdict_id INTEGER PRIMARY KEY, promise_id TEXT, verdict TEXT)")
            conn.execute("CREATE TABLE quarantined "
                         "(quarantine_id INTEGER PRIMARY KEY, promise_id TEXT, reason_codes_json TEXT)")
            conn.execute("CREATE TABLE candidates "
                         "(promise_id TEXT PRIMARY KEY, canonical_slug TEXT)")
            conn.execute("INSERT INTO verdicts (promise_id, verdict) VALUES ('T2', 'kept')")
            conn.commit()

            complete = AgentLane(lane_root, timeout_seconds=0).completion
            as_of = date(2026, 12, 16)
            results = []
            for pid in ("T1", "T2"):
                lead = {"promise_id": pid, "promise_text": QUOTE,
                        "entity": "Test Department"}
                research = _research(_fixture_source(sources, pid))
                result = await audit_record(
                    conn, root=sources, staging_root=staging, lead=lead,
                    research=research, complete=complete, as_of=as_of,
                    search_exhausted=True, retry_quarantined=False,
                )
                results.append(result)
                print(json.dumps(result, ensure_ascii=False), flush=True)

            by_id = {item["promise_id"]: item for item in results}
            timed_out = by_id["T1"]
            self.assertEqual(timed_out["status"], "blocked")
            self.assertEqual(timed_out["reason"], "MODEL_TIMEOUT")
            self.assertNotEqual(
                conn.execute("SELECT COUNT(*) FROM quarantined WHERE promise_id='T1'").fetchone()[0], 1,
                "a timed-out record must not be written as a quarantine finding",
            )
            published = by_id["T2"]
            self.assertEqual(published["status"], "published")
            self.assertEqual(published["verdict"], "kept")
            conn.close()


if __name__ == "__main__":
    unittest.main()
