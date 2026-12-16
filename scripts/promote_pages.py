#!/usr/bin/env python3
"""Promote a staged Pages artifact to the live snapshot, with guards.

Only a reviewed Pages artifact produced by the standard export may enter the
published site. Review-only v2 snapshots (snapshot_kind
candidate_not_published) and anything that is not a staged Pages artifact
(missing database_status/metadata/promises) are rejected WITHOUT touching
the live file.

Rollback: the previous live snapshot is kept at <live>.prev; restore with
``cp docs/data.json.prev docs/data.json``.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_KEYS = ("database_status", "metadata", "promises")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", required=True,
                        help="Staged data.json produced by the standard export")
    parser.add_argument("--live", default=str(REPO_ROOT / "docs" / "data.json"),
                        help="Live snapshot to replace (default: docs/data.json)")
    args = parser.parse_args(argv)

    staged = Path(args.staged)
    live = Path(args.live)
    try:
        payload = json.loads(staged.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"refusing promotion: cannot read staged artifact: {exc}",
              file=sys.stderr)
        return 2
    if not isinstance(payload, dict):
        print("refusing promotion: staged artifact is not a JSON object",
              file=sys.stderr)
        return 2
    if payload.get("snapshot_kind") == "candidate_not_published":
        print("refusing promotion: staged file is a review-only v2 snapshot "
              "(snapshot_kind candidate_not_published); it can never enter "
              "the published site", file=sys.stderr)
        return 3
    missing = [key for key in REQUIRED_KEYS
               if not isinstance(payload.get(key), (dict, list))]
    if missing:
        print(f"refusing promotion: staged file is not a Pages artifact; "
              f"missing: {', '.join(missing)}", file=sys.stderr)
        return 3
    if live.exists():
        backup = live.with_name(live.name + ".prev")
        shutil.copyfile(live, backup)
    else:
        backup = None
    shutil.copyfile(staged, live)
    promises = payload["promises"]
    print(f"promoted {len(promises)} promises to {live}"
          + (f"; previous snapshot kept at {backup}" if backup else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
