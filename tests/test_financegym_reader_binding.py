"""Fictional claims only. No human responses are used for regression tests."""

import csv
import unittest
from io import StringIO

from evaluations.financegym_v2.evaluator.repair21 import assessment, reader


def csv_text(lines):
    out = StringIO()
    csv.writer(out).writerows(lines)
    return out.getvalue()


class BoundGrades(unittest.TestCase):
    def setUp(self):
        self.first = "1" * 32
        self.second = "2" * 32
        url1 = "https://example.org/earnings"
        url2 = "https://example.org/funding"
        self.original = {
            "question": "Which exposure matters?",
            "cutoff": "2024-05-02",
            "criteria": {"pre": ["size", "basis", "ratio", "impact"], "post": []},
            "support": {
                "P1": {
                    "available": "2024-05-01",
                    "text": "Sales rose by 12%.",
                    "locator": "table one",
                    "url": url1,
                },
                "P2": {
                    "available": "2024-05-01",
                    "text": "Debt due in one year rose.",
                    "locator": "table two",
                    "url": url2,
                },
            },
            "report": f"Sales rose this year. [P1, table one](<{url1}>)\nDebt also increased. [P2, table two](<{url2}>)",
        }
        self.rows = {
            self.first: self.original,
            self.second: {**self.original, "report": "", "support": {}},
        }
        self.lines = list(
            csv.reader(StringIO(reader.materials(self.rows)["scores.csv"].decode()))
        )
        for line in self.lines[1:]:
            line[3:] = [
                "2",
                "Sales rose this year.",
                "P1",
                "Sales rose",
                "This is a mechanical test only.",
                "no",
            ]

    def test_disallow_links_labels_and_wrong_paragraph(self):
        for bad in [
            "https://",
            "example.org",
            "table one",
            "[P1, table",
            "this year. [P1",
            "Debt also increased.",
        ]:
            self.lines[1][4] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reader.validate(self.rows, csv_text(self.lines))

    def test_swapped_link_destinations_and_locators_cannot_bind(self):
        report = self.original["report"]
        for wrong in [
            report.replace("earnings", "SWAP")
            .replace("funding", "earnings")
            .replace("SWAP", "funding"),
            report.replace("table one", "table four"),
        ]:
            self.original["report"] = wrong
            with self.assertRaises(ValueError):
                reader.validate(self.rows, csv_text(self.lines))

    def test_support_compact_and_multiple_citations_without_accepting_definitions(self):
        self.original["report"] = (
            "Sales rose this year. [P1, table one][source-P1] [P2][source-P2]\n[source-P1]: <https://example.org/earnings>\n[source-P2]: <https://example.org/funding>"
        )
        self.lines[1][5:7] = ["P2", "Debt due in one year"]
        self.assertEqual(
            reader.validate(self.rows, csv_text(self.lines))[self.first]["historical"],
            12,
        )
        self.lines[1][4] = "source-P2"
        with self.assertRaises(ValueError):
            reader.validate(self.rows, csv_text(self.lines))
        self.lines[1][4] = "Sales rose this year."
        self.original["report"] = self.original["report"].replace(
            "[P2][source-P2]", "[P2][source-P1]"
        )
        with self.assertRaises(ValueError):
            reader.validate(self.rows, csv_text(self.lines))

    def score(self, *sheets):
        return assessment.process(self.rows, {"all": set(self.rows)}, sheets)

    def test_missing_release_is_zero_but_is_never_human_agreement(self):
        left = csv_text(self.lines).encode()
        result = self.score(left)
        self.assertIsNone(result["agreement_on_returned_items"])
        self.assertFalse(result["independence_verified"])
        one = result["sheets"][0]["groups"]["all"]
        self.assertEqual(one["missing"], 1)
        self.assertEqual(one["axes"]["historical"]["points"], 12)
        self.assertEqual(one["axes"]["historical"]["maximum"], 48)
        self.assertEqual(one["axes"]["historical"]["score_pct"], 25)
        self.assertEqual(one["axes"]["forecast"]["maximum"], 32)
        self.assertEqual(one["axes"]["forecast"]["coverage_pct"], 50)
        self.assertEqual(one["axes"]["forecast"]["mean_when_addressed"], 2)
        self.assertEqual(one["per_item"]["H6"]["zeros"], 1)
        self.lines[1][3] = "0"
        self.lines[1][4:7] = ["", "", ""]
        self.lines[1][8] = "yes"
        self.lines[-1][3] = "3"
        right = csv_text(self.lines).encode()
        result = self.score(left, right)
        both = result["agreement_on_returned_items"]
        self.assertEqual(both["all"]["paired_marks"], 10)
        self.assertEqual(both["all"]["exact_rate"], 0.8)
        self.assertEqual(both["all"]["difference_over_one"], 1)
        self.assertEqual(both["historical"]["paired_marks"], 6)
        self.assertEqual(both["forecast"]["paired_marks"], 4)
        self.assertEqual(
            result["sheets"][1]["groups"]["all"]["reports_with_material_error"], 1
        )
        self.assertEqual(
            result["sheets"][1]["groups"]["all"]["axes"]["forecast"]["at_least_three"],
            1,
        )
        self.assertEqual([d["item"] for d in result["review_required"]], ["H1"])

    def test_disagreement_and_zero_variance(self):
        result = assessment.agreement([(0, 0), (4, 0), (4, 4)])
        self.assertEqual(result["linear_weighted_kappa"], 0.4)
        self.assertEqual(
            assessment.agreement([(3, 1), (1, 3)])["linear_weighted_kappa"], -1
        )
        self.assertIsNone(assessment.agreement([(0, 0)] * 5)["linear_weighted_kappa"])
        self.assertIsNone(assessment.distribution([0] * 3)["mean_when_addressed"])

    def test_duplicate_responses_not_independent_even_after_csv_resave(self):
        left = csv_text(self.lines)
        with self.assertRaises(ValueError):
            self.score(left.encode(), left.replace("\r\n", "\n").encode("utf-8-sig"))
        with self.assertRaises(ValueError):
            self.score()
        with self.assertRaises(ValueError):
            self.score(left.encode(), csv_text(self.lines[:-1]).encode())
        with self.assertRaises(ValueError):
            self.score(reader.materials(self.rows)["scores.csv"])

    def test_cannot_use_a_url_in_the_source_as_the_source_quote(self):
        self.original["support"]["P1"]["text"] += " https://example.org/wrong"
        for bad in ["https://", "example.org/wrong"]:
            self.lines[1][6] = bad
            with self.assertRaises(ValueError):
                self.score(csv_text(self.lines).encode())

    def test_each_citation_must_pass_location_controls(self):
        result = assessment.exercise(self.rows)
        self.assertEqual(result["positive_locations"], 2)
        self.assertEqual(result["label_rejections"], 2)
        self.assertEqual(result["url_rejections"], 2)
        self.assertTrue(result["whole_invalid_sheet_rejected"])

    def test_only_matching_first_attempts_are_compared(self):
        ledger = reader.read(reader.P / "quality-receipts.json")["rows"]
        ids = {str(n): k for n, k in enumerate(reversed(list(ledger)))}
        groups = assessment.cohorts(ids, ledger)
        first = groups["first_attempts"]
        repeat = groups["targeted_repeats"]
        self.assertEqual((len(first), len(repeat), len(first | repeat)), (24, 6, 30))
        expected = set()
        for arm in ("adaptive", "team", "single"):
            group = groups["matched_first_" + arm]
            self.assertEqual(len(group), 6)
            self.assertLess(group, first)
            self.assertTrue(all(ledger[ids[k]]["ticket"]["arm"] == arm for k in group))
            events = {ledger[ids[k]]["ticket"]["question"] for k in group}
            self.assertEqual(len(events), 6)
            if expected:
                self.assertEqual(events, expected)
            expected = events
        ids["0"] = ids["1"]
        with self.assertRaises(ValueError):
            assessment.cohorts(ids, ledger)
