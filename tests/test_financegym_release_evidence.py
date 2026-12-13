"""Bind diagnostic scores to the reviewed bytes and keep offline edits out of the numerator."""

from unittest import TestCase

from evaluations.financegym_v2 import development_spend as costs
from evaluations.financegym_v2.quality_account import pinned

ROOT = costs.ROOT / "paired-confirmation"
DIAGNOSTICS = "4a5650020196ce6da0a0c40c2b46b65e8e54ba0852a942c4627fc1b7bbfd7dcd"
REPLAY = "49cd04a69b95955dc429f4e1a1e1c1420a0b1c5a5ef64fe356cc24f5a8ac97a4"


class ReleaseEvidenceTests(TestCase):
    def test_no_credit_for_interrupted_or_withheld_reports(self):
        snapshots = pinned(ROOT / "diagnostics.json", DIAGNOSTICS)["studies"]
        self.assertEqual(set(snapshots), {"paired-retest", "paired-confirmation"})
        for name, study in snapshots.items():
            registration, _, ops_hash = costs.STUDIES[name]
            events = pinned(costs.ROOT / name / "operations.json", ops_hash)
            self.assertEqual(study["registration"], registration)
            self.assertEqual(len(study["assignments"]), 4)
            for grade, run in zip(study["assignments"], events["rows"], strict=True):
                self.assertEqual(grade["slot"], run["slot"])
                self.assertEqual(grade["result"], run["state"])
                self.assertEqual(grade["release_sha256"], run["release_digest"])
                self.assertEqual(len(grade["history"]), 4)
                self.assertEqual(len(grade["outlook"]), 3)
                self.assertEqual(len(grade["diagnostic"]), 10)
                marks = (
                    grade["history"]
                    + grade["outlook"]
                    + list(grade["diagnostic"].values())
                )
                self.assertTrue(all(type(m) is int and 0 <= m <= 4 for m in marks))
                if not run["passed_release"]:
                    self.assertEqual(sum(marks), 0)
                    self.assertFalse(grade["original_useful"])
                    self.assertFalse(grade["stricter_quality"])
                if grade["original_useful"]:
                    self.assertGreaterEqual(sum(grade["history"]), 12)
                    self.assertGreaterEqual(sum(grade["outlook"]), 9)

    def test_changed_drafts_are_separate_from_reviewed_reports(self):
        evidence = pinned(ROOT / "replay-proof.json", REPLAY)
        drafts = evidence["draft_checks"]
        self.assertEqual(len({(d["slot"], d["draft"]) for d in drafts}), 8)
        self.assertEqual(sum(d["retained"] for d in drafts), 99)
        self.assertEqual(sum(d["added"] for d in drafts), 4)
        for d in drafts:
            self.assertEqual(d["requires_new_review"], not d["unchanged"])
            self.assertEqual(d["new_errors"], [])
        for p in evidence["statement_replay"]:
            self.assertTrue(p["before_publication_denied"])
            self.assertEqual(p["previous_matches"], 0)
            self.assertGreater(p["repaired_matches"], 0)
            self.assertFalse(p["report_digest_changed"])
