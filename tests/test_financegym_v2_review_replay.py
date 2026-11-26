"""Offline release-identity, source binding, and blind packet checks."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo as demo
from evaluations.financegym_v2.evaluator import review_replay as replay
from evaluations.financegym_v2.evaluator import transfer_grade
from scripts.sol_baseline import json_bytes


class DiagnosticReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        task, docs = demo.case()
        assemble = w.assemble
        captured = {}

        def grab(task, needs, draft, evidence, math):
            captured["draft"] = draft.model_dump()
            return assemble(task, needs, draft, evidence, math)

        with patch.object(w, "assemble", side_effect=grab):
            result = w.research(task, lambda jobs, cutoff: docs, demo.response)
        original = result["history"][0]
        cls.frame = {
            "stage": "review.initial",
            "memo": result["memo"],
            "task": task.public(),
            "needs": result["needs"],
            "passages": result["evidence"],
            "operations": [],
            **captured,
            "calculation_sha256": w.digest(json_bytes({})),
            "review": original["review"],
            "inputs_sha256": original["inputs_sha256"],
            "original_memo_sha256": original["reviewed_sha256"],
            "carried_findings": {},
            "reviewer_request_sha256": "test-request",
            "reviewer_output_receipt_sha256": "test-response",
            "writer_receipts": {"lead.memo": "test-writer"},
        }

    def test_only_exact_reviewed_text_and_fully_passing_checks_are_eligible(self):
        a = copy.deepcopy(self.frame)
        self.assertEqual(replay.recheck(a)["decision"], "eligible_unchanged")
        a["draft"]["answers"][0]["claims"][0]["text"] += " The figure was an estimate."
        changed = replay.recheck(a)
        self.assertEqual(changed["decision"], "needs_new_review")
        self.assertNotEqual(
            changed["original_memo_sha256"], changed["recompiled_memo_sha256"]
        )
        a = copy.deepcopy(self.frame)
        a["review"]["checks"][0]["grade"] = "partial"
        self.assertEqual(replay.recheck(a)["decision"], "withheld")
        a["review"] = self.frame["review"]
        a["carried_findings"] = {
            "omitted": ["previous reviewer omission still unresolved"]
        }
        self.assertEqual(replay.recheck(a)["decision"], "withheld")

    def test_changed_dated_inputs_or_reviewed_bytes_block_recheck(self):
        for key in ("passages", "memo", "needs"):
            frame = copy.deepcopy(self.frame)
            if key == "memo":
                frame[key] += " "
            else:
                frame[key].pop(next(iter(frame[key])))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "changed"):
                replay.recheck(frame)

    def test_blind_packet_covers_every_arm_and_keeps_operator_metadata_private(self):
        rows = []
        for case in ("airline", "cpi", "retail"):
            for arm in ("single", "team"):
                a = copy.deepcopy(self.frame)
                frames = [] if arm == "single" else [a]
                if case == "retail" and frames:
                    a["draft"]["answers"][0]["claims"][0]["text"] += (
                        " This was an estimate."
                    )
                rows.append(
                    {
                        "case": case,
                        "arm": arm,
                        "original_state": "failed" if arm == "single" else "withheld",
                        "attempts": frames,
                    }
                )
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                replay,
                "capture",
                return_value={"registration": "fixture", "rows": rows},
            ),
        ):
            directory = Path(tmp) / "diagnostic"
            with patch.object(
                transfer_grade.study, "locked", wraps=transfer_grade.study.locked
            ) as locked:
                audit = replay.packet(directory)
                self.assertFalse(
                    any(c.args[0] == "grading.json" for c in locked.call_args_list)
                )
            reader = directory / "reader"
            self.assertEqual(
                {p.name for p in reader.iterdir()}, {"reports.json", "sheet.json"}
            )
            reports = json.loads((reader / "reports.json").read_bytes())
            self.assertEqual(
                (audit["enrolled"], audit["eligible"], len(reports)), (6, 2, 6)
            )
            self.assertEqual(sum(not v["memo"] for v in reports.values()), 4)
            self.assertTrue(
                all("arm" not in v and "realized" not in v for v in reports.values())
            )
            self.assertTrue((directory / "operator/replay.json").exists())
            with self.assertRaisesRegex(ValueError, "already exists"):
                replay.packet(directory)
