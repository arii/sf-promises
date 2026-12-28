"""Drawer render test: the inspect drawer shows exactly what the export carries.

The drawer's verdict-timeline and provenance HTML builders live in a marked
pure block of docs/app.js (SFPDRAWER_PURE_START .. SFPDRAWER_PURE_END). This
test executes that block with node over docs/data.json and asserts:

- a verdict timeline renders if and only if verdict_history has more than one
  entry (single-verdict records keep the static chip);
- P83 — the sole kept_then_reversed record — renders the two-step timeline
  with its exported dates;
- check provenance lines render model/reviewer/run/date only when the export
  records them.
"""
import json
import subprocess
import unittest
from pathlib import Path

APP_JS = Path("docs/app.js")
DATA_JSON = Path("docs/data.json")
REPO_ROOT = Path(__file__).resolve().parent.parent
PURE_START = "/* SFPDRAWER_PURE_START */"
PURE_END = "/* SFPDRAWER_PURE_END */"

NODE_HARNESS = """
const fs = require('fs');
const src = fs.readFileSync('docs/app.js', 'utf8');
const start = src.indexOf('/* SFPDRAWER_PURE_START */');
const end = src.indexOf('/* SFPDRAWER_PURE_END */');
if (start < 0 || end < 0) {
  console.error('pure drawer block missing from docs/app.js');
  process.exit(2);
}
const window = {};
new Function('window', src.slice(start, end + '/* SFPDRAWER_PURE_END */'.length) + '\\nwindow.SFPDrawer = SFPDrawer;')(window);
const data = JSON.parse(fs.readFileSync('docs/data.json', 'utf8'));
const SFPDrawer = window.SFPDrawer;
const p83 = data.promises.find(p => p.promise_id === 'P83');
const p02 = data.promises.find(p => p.promise_id === 'P02') || data.promises[0];
console.log(JSON.stringify({
  p83: SFPDrawer.verdictTimelineHtml(p83.verdict_history),
  p83_decided_at: p83.verdict_history[p83.verdict_history.length - 1].decided_at || null,
  p02: SFPDrawer.verdictTimelineHtml(p02.verdict_history),
  perRecord: data.promises.map(p => ({
    id: p.promise_id,
    n: (p.verdict_history || []).length,
    html: SFPDrawer.verdictTimelineHtml(p.verdict_history)
  })),
  provenanceFull: SFPDrawer.checkProvenanceHtml({
    check: 'authenticity_domain', passed: true,
    model_id: 'model-x', checked_by: 'durability_cron',
    run_id: 'RUN_abcd1234', checked_at: '2026-11-14T09:35:18Z'
  }),
  provenanceEmpty: SFPDrawer.checkProvenanceHtml({ check: 'accuracy_quote', passed: true }),
  provenanceMissing: SFPDrawer.checkProvenanceHtml(undefined),
  noSpeaker: (() => {
    const p = { checks: ['authenticity_domain', 'authenticity_hash', 'accuracy_quote',
      'accuracy_date', 'verdict_rubric'].map(c => ({ check: c, passed: true })),
      relevance: { score: 8 } };
    const o = SFPDrawer.drawerCheckOutcomes(p);
    return { outcomes: o, summary: SFPDrawer.drawerChecksSummary(o, p) };
  })(),
  allPass: (() => {
    const p = { checks: ['authenticity_domain', 'authenticity_hash', 'accuracy_quote',
      'authenticity_speaker', 'accuracy_date', 'verdict_rubric'].map(c => ({ check: c, passed: true })),
      relevance: { score: 7 } };
    const o = SFPDrawer.drawerCheckOutcomes(p);
    return { outcomes: o, summary: SFPDrawer.drawerChecksSummary(o, p) };
  })(),
  explicitFail: (() => {
    const p = { checks: [{ check: 'accuracy_quote', passed: false, reason: 'quote not found' }],
      relevance: { score: 7 } };
    const o = SFPDrawer.drawerCheckOutcomes(p);
    return { outcomes: o, summary: SFPDrawer.drawerChecksSummary(o, p) };
  })(),
  noRelevance: (() => {
    const p = { checks: [] };
    const o = SFPDrawer.drawerCheckOutcomes(p);
    return { outcomes: o, summary: SFPDrawer.drawerChecksSummary(o, p) };
  })(),
  avatar: SFPDrawer.entityAvatarHtml({ entityImagePath: 'media/entities/mayor-160.webp', entityImageCredit: 'A <b>Author</b> / CC BY 4.0' }),
  avatarNone: SFPDrawer.entityAvatarHtml({ entityImagePath: '' }),
  avatarRemote: SFPDrawer.entityAvatarHtml({ entityImagePath: 'https://evil.example/x.png' }),
  avatarTraversal: SFPDrawer.entityAvatarHtml({ entityImagePath: '../x.png' }),
  viewPartial: SFPDrawer.drawerChecksSummaryView({ kind: 'partial', passed: 2, failures: 0, unrecorded: 5 }),
  viewFail: SFPDrawer.drawerChecksSummaryView({ kind: 'fail', passed: 5, failures: 2, unrecorded: 0 }),
  viewPass: SFPDrawer.drawerChecksSummaryView({ kind: 'pass', passed: 7, failures: 0, unrecorded: 0 }),
  viewUnknown: (() => { try { SFPDrawer.drawerChecksSummaryView({ kind: 'mystery', passed: 7 }); return 'no throw'; } catch (e) { return String(e.message); } })(),
  contraNone: SFPDrawer.drawerContradictionView({ promise_id: 'X', has_contradictory_evidence: false, verdict_supporting_evidence_count: 2, verdict_contradicting_evidence_count: 0 }),
  contraOld: SFPDrawer.drawerContradictionView({ promise_id: 'X', has_contradictory_evidence: true, verdict_supporting_evidence_count: 4, verdict_contradicting_evidence_count: 0, refuting_evidence_count: 4 }),
  contraCount: SFPDrawer.drawerContradictionView({ promise_id: 'Z', has_contradictory_evidence: false, verdict_supporting_evidence_count: 2, verdict_contradicting_evidence_count: 2, refuting_evidence_count: 2 }),
  contraMissing: (() => { try { SFPDrawer.drawerContradictionView({ promise_id: 'Y' }); return 'no throw'; } catch (e) { return String(e.message); } })(),
  lowRelevance: SFPDrawer.drawerCheckOutcomes({ checks: [], relevance: { score: 3 } }).relevance_gate
}));
"""


def run_harness():
    proc = subprocess.run(
        ["node", "-e", NODE_HARNESS], capture_output=True, text=True, timeout=60, cwd=REPO_ROOT
    )
    if proc.returncode != 0:
        raise AssertionError(f"node drawer harness failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


class TestChecksSummaryView(unittest.TestCase):
    def setUp(self):
        self.out = run_harness()

    def test_only_a_full_pass_gets_the_green_check(self):
        self.assertEqual(self.out["viewPass"]["icon"], "\u2713")
        self.assertNotEqual(self.out["viewPartial"]["icon"], "\u2713")
        self.assertNotEqual(self.out["viewFail"]["icon"], "\u2713")

    def test_partial_and_fail_labels_state_the_gap(self):
        self.assertEqual(
            self.out["viewPartial"]["label"],
            "2/7 Verification Checks Recorded as Passed \u00b7 5 not recorded",
        )
        self.assertIn("2 failed", self.out["viewFail"]["label"])
        self.assertEqual(self.out["viewPass"]["label"], "7/7 Verification Checks Recorded as Passed")

    def test_unknown_kind_fails_loudly_not_green(self):
        self.assertIn("unknown summary kind mystery", self.out["viewUnknown"])


class TestContradictionBanner(unittest.TestCase):
    def setUp(self):
        self.out = run_harness()

    def test_no_banner_when_record_says_no_conflict(self):
        self.assertIsNone(self.out["contraNone"])

    def test_refuting_count_never_stands_in_for_verdict_contradicting(self):
        # refuting_evidence_count is the broken-side count: the supporting side on a broken verdict.
        self.assertEqual(self.out["contraOld"], {"supporting": 4, "contradicting": 0})

    def test_recorded_contradicting_count_keeps_the_banner(self):
        self.assertEqual(self.out["contraCount"], {"supporting": 2, "contradicting": 2})

    def test_missing_flag_fails_loudly(self):
        self.assertIn("has no has_contradictory_evidence flag", self.out["contraMissing"])

    def test_published_records_banner_only_when_flagged(self):
        import json
        records = json.loads(DATA_JSON.read_text())
        records = records.get("promises", records)
        for p in records:
            self.assertIsInstance(p.get("has_contradictory_evidence"), bool, p["promise_id"])


class TestDrawerTimeline(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DATA_JSON.exists(), "docs/data.json must exist")
        self.out = run_harness()

    def test_p83_two_step_timeline_with_dates(self):
        html = self.out["p83"]
        self.assertTrue(html, "P83 (2 verdict rows) must render a timeline")
        self.assertIn("Kept", html)
        self.assertIn("Later closed / reversed", html)
        self.assertEqual(html.count("verdict-chip"), 2, "timeline has exactly two steps")
        self.assertIn("drawer-timeline-arrow", html)
        # The newest entry's exported decided_at renders as a month name.
        decided = self.out["p83_decided_at"]
        self.assertTrue(decided, "P83's newest verdict row carries decided_at")
        from datetime import date
        d = date.fromisoformat(decided[:10])
        self.assertIn(d.strftime("%B %Y"), html)

    def test_single_verdict_record_has_no_timeline(self):
        self.assertIsNone(self.out["p02"], "single-verdict record must not render a timeline")

    def test_timeline_iff_history_longer_than_one(self):
        for r in self.out["perRecord"]:
            self.assertEqual(
                bool(r["html"]), r["n"] > 1,
                f"{r['id']}: timeline truthiness must match history length {r['n']}",
            )
        # Every committed multi-verdict record renders a timeline. Calibrated
        # on the first DB-backed export: 14 records carry real multi-verdict
        # histories (re-opens, arbitrator corrections, the P82 durability
        # recheck). The earlier "exactly P83" pin matched the offline
        # snapshot, whose synthesized histories gave every record one entry.
        with_timeline = [r["id"] for r in self.out["perRecord"] if r["html"]]
        self.assertIn("P83", with_timeline, "P83 must render its two-step timeline")
        self.assertEqual(
            with_timeline,
            [r["id"] for r in self.out["perRecord"] if r["n"] > 1],
            "timeline set must equal the multi-verdict set",
        )

    def test_provenance_line_carries_exported_fields(self):
        html = self.out["provenanceFull"]
        self.assertIn("model model-x", html)
        self.assertIn("reviewer durability_cron", html)
        self.assertIn("run RUN_abcd1234", html)
        self.assertIn("2026-11-14", html)

    def test_provenance_empty_when_export_has_none(self):
        self.assertEqual(self.out["provenanceEmpty"], "")
        self.assertEqual(self.out["provenanceMissing"], "")


class TestDrawerChecks(unittest.TestCase):
    def setUp(self):
        self.out = run_harness()

    def test_missing_speaker_check_is_not_recorded(self):
        out = self.out["noSpeaker"]
        self.assertEqual(out["outcomes"]["authenticity_speaker"]["status"], "unrecorded")
        for check in ("authenticity_domain", "authenticity_hash", "accuracy_quote",
                      "accuracy_date", "verdict_rubric"):
            self.assertEqual(out["outcomes"][check]["status"], "pass", check)
        self.assertEqual(out["summary"]["kind"], "partial")
        self.assertEqual(out["summary"]["unrecorded"], 1)
        self.assertEqual(out["summary"]["passed"], 6)

    def test_all_seven_recorded_passes_show_all_pass(self):
        self.assertEqual(self.out["allPass"]["summary"]["kind"], "pass")
        self.assertEqual(self.out["allPass"]["summary"]["passed"], 7)

    def test_explicit_failure_stays_a_failure_with_reason(self):
        fail = self.out["explicitFail"]
        self.assertEqual(fail["outcomes"]["accuracy_quote"]["status"], "fail")
        self.assertEqual(fail["outcomes"]["accuracy_quote"]["reason"], "quote not found")
        self.assertEqual(fail["summary"]["kind"], "fail")
        self.assertEqual(fail["summary"]["failures"], 1)

    def test_missing_relevance_is_not_a_pass(self):
        self.assertEqual(self.out["noRelevance"]["outcomes"]["relevance_gate"]["status"], "unrecorded")
        self.assertNotEqual(self.out["noRelevance"]["summary"]["kind"], "pass")
        self.assertEqual(self.out["lowRelevance"]["status"], "fail")

    def test_entity_avatar_renders_same_origin_image_with_credit(self):
        html = self.out["avatar"]
        self.assertIn('src="media/entities/mayor-160.webp"', html)
        self.assertIn("CC BY 4.0", html)
        self.assertNotIn("<b>", html)  # credit is escaped

    def test_entity_avatar_absent_or_unsafe_path_renders_nothing(self):
        for key in ("avatarNone", "avatarRemote", "avatarTraversal"):
            self.assertEqual(self.out[key], "", key)

    def test_drawer_has_no_default_relevance_or_pass_assumption(self):
        src = APP_JS.read_text()
        self.assertNotIn("{ score: 8, real: 2", src)
        self.assertIn("NOT RECORDED", src)


if __name__ == "__main__":
    unittest.main()
