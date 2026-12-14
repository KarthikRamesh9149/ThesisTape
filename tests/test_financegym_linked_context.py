"""A changed prediction can invalidate an otherwise correct earlier falsifier."""

import unittest

from evaluations.financegym_v2 import batch_recovery as rc
from evaluations.financegym_v2 import workflow as w


def claim(text):
    return w.Claim(
        mode="conditional",
        text=text,
        citations=[{"passage": "P1", "quote": "Industry input prices have risen"}],
    )


class LinkedOutlook(unittest.TestCase):
    def setUp(self):
        self.draft = w.Draft(
            answers=[
                w.Answer(
                    need="R1",
                    claims=[claim("The company may face a higher input bill.")],
                )
            ],
            outlook=w.Outlook(
                base_case=claim(
                    "Vendor A is likely to beat vendor B on first shipments."
                ),
                mechanism=claim("Long lead times limit near-term shipments."),
                horizon=claim("The next quarterly update will show the impact."),
                alternative=claim("A capacity expansion could ease delays."),
                reversal=claim("Vendor B shipping first would overturn the ranking."),
            ),
        )
        self.new_call = (
            "Both suppliers could ship late, with no clear lead between them."
        )
        self.new_reversal = "Normal delivery times despite limited capacity would weaken the delay forecast."

    def revise(self, targets, **items):
        patch = rc.RecoveryPatch(
            edits=[rc.ItemEdit(item=k, claims=[claim(s)]) for k, s in items.items()]
        )
        return rc.apply_correction(self.draft, patch, targets)

    def test_repair_updates_old_reversal_alongside_changed_base(self):
        result = self.revise(
            {"base_case"}, base_case=self.new_call, reversal=self.new_reversal
        )
        self.assertEqual(result.outlook.reversal.text, self.new_reversal)
        self.assertEqual(result.outlook.base_case.text, self.new_call)
        self.assertEqual(result.outlook.mechanism, self.draft.outlook.mechanism)
        self.assertEqual(result.answers, self.draft.answers)
        self.assertIn("Vendor B", self.draft.outlook.reversal.text)

    def test_secondary_edit_requires_real_change_to_disputed_prediction(self):
        for base in [{}, {"base_case": " " + self.draft.outlook.base_case.text + " "}]:
            with (
                self.subTest(base=base),
                self.assertRaisesRegex(w.ModelContractError, "changed base"),
            ):
                self.revise({"base_case"}, reversal=self.new_reversal, **base)

    def test_only_linked_items_are_editable(self):
        self.assertEqual(
            rc.dependent_outlook(self.draft, {"base_case", "horizon"}),
            {"mechanism", "alternative", "reversal"},
        )
        self.assertEqual(
            rc.dependent_outlook(w.Draft(answers=[], outlook=None), {"base_case"}),
            set(),
        )
        for targets, edits in [
            ({"base_case"}, {"base_case": self.new_call, "R1": self.new_call}),
            ({"R1"}, {"reversal": self.new_reversal}),
            ({"mechanism"}, {"alternative": self.new_reversal}),
            ({"reversal"}, {"base_case": self.new_call}),
        ]:
            with (
                self.subTest(targets=targets),
                self.assertRaisesRegex(w.ModelContractError, "affected items"),
            ):
                self.revise(targets, **edits)

    def test_correction_cannot_move_a_verified_calculation(self):
        self.draft.outlook.alternative = claim(
            "If demand improves, the new margin could reach {{C1}}."
        )
        with self.assertRaisesRegex(w.ModelContractError, "calculation"):
            self.revise(
                {"base_case"},
                base_case=self.new_call,
                reversal="A decline to {{C1}} would matter.",
            )
        with self.assertRaisesRegex(w.ModelContractError, "calculation"):
            self.revise(
                {"base_case"},
                base_case=self.new_call,
                alternative="Higher output would reverse delays.",
            )


class AnswerIdentifiers(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "needs": {
                "R1": {"anchor": "changes in wholesale orders"},
                "R2": {"anchor": "current vehicle prices"},
            }
        }

    def parse(self, *ids):
        data = w.Draft(
            answers=[
                w.Answer(need=i, claims=[claim("The data support a cautious outlook.")])
                for i in ids
            ],
            outlook=None,
        )
        return w.decode(data.model_dump_json(), w.Draft, self.payload)

    def test_labelled_id_preserves_original_text_and_its_unique_owner(self):
        parsed = self.parse("R2 — Vehicle prices", "R1 — wholesale orders")
        self.assertEqual(parsed, self.parse("R2", "R1"))

    def test_ambiguous_wrong_swapped_or_duplicate_ids_still_fail(self):
        for ids in [
            ("R2 — wholesale orders",),
            ("R1 — wholesale orders", "R1"),
            ("R3 — wholesale orders",),
            ("R1 — wholesale order",),
            ("R1 — falling wholesale orders",),
        ]:
            with self.subTest(ids=ids), self.assertRaises(w.ModelContractError):
                self.parse(*ids)
        self.payload["needs"]["R3"] = {"anchor": "a rebound in wholesale orders"}
        with self.assertRaises(w.ModelContractError):
            self.parse("R1 — wholesale orders")


class OperatingContext(unittest.TestCase):
    def test_broker_opinion_requires_operating_context(self):
        from evaluations.financegym_v2 import issuer_events as ev

        self.assertTrue(
            ev.relevant("Why did the brokerage upgrade Pioneer given weak phone sales?")
        )
        self.assertTrue(
            ev.relevant("Do recent demand trends support the new price target?")
        )
        self.assertFalse(
            ev.relevant("Is the recent change in a bond rating warranted?")
        )
        self.assertFalse(ev.relevant("How will higher customer demand affect delays?"))
        rec = dict(
            zip(
                ev.FIELDS,
                [
                    ["0000000001-24-000121"],
                    ["8-K"],
                    ["2024-03-31"],
                    ["2024-04-01T02:40:00Z"],
                    ["release.htm"],
                    ["2.02"],
                ],
                strict=True,
            )
        )
        q = "Why did the analyst upgrade Pioneer given weak phone sales?"
        self.assertEqual(len(ev._eligible(rec, "1", "2024-04-01", q)), 1)
        self.assertFalse(ev._eligible(rec, "1", "2024-03-31", q))
        self.assertFalse(ev._eligible(dict(rec, items=["8.01"]), "1", "2024-04-01", q))

    def test_only_relevant_same_edition_customer_baseline_enters_the_packet(self):
        from dataclasses import replace

        from evaluations.financegym_v2 import evidence as es

        base = es.Passage(
            "Quarterly results",
            "https://example.org/a",
            "https://example.org/a",
            "SEC EDGAR",
            "2024-04-24",
            "sec_current_report",
            "EX-99.1 release · 0000000001-24-000121",
            "Traffic declined despite recent promotions.",
        )
        active = replace(
            base,
            text="90-day active members were 24 million, up 3% from the prior year.",
        )
        question = "What could recent customer traffic and promotions mean for sales?"
        excluded = [
            replace(active, available="2024-05-01"),
            replace(active, edition="https://example.org/b"),
            replace(active, kind="wayback"),
            replace(
                active, text="We expect paid members to increase by 3% from last year."
            ),
            replace(active, text="Active members reached one million."),
            replace(
                active, text="We forecast active members up 5% compared to last year."
            ),
        ]
        args = (
            {"P1": base},
            [active, *excluded, active],
            question,
            es.day(base.available),
        )
        self.assertEqual(es.membership_context(*args, 200), [active])
        self.assertEqual(es.membership_context(*args, len(active.text) - 1), [])
        self.assertEqual(es.membership_context(args[0], excluded, *args[2:], 200), [])
        self.assertEqual(es.membership_context({"P1": active}, *args[1:], 200), [])
        self.assertEqual(
            es.membership_context(
                args[0], args[1], "When is the company merger?", args[3], 200
            ),
            [],
        )
        self.assertIn(
            active, es.find_primary(args[0], args[1], question, base.available).values()
        )
