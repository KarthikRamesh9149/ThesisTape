"""Zero-network regression cases. No recorded answers or evaluation labels in production."""

import json
import unittest

from evaluations.financegym_v2 import statcan_cpi, table_claims
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo

HEADER = "November December January February March April 2023 2023 2024 2024 2024 2024 year-over-year % change"
ROWS = "CPI-median4,6 3.4 3.4 3.2 3.1 2.9 2.6 CPI-trim4,7 3.5 3.7 3.4 3.2 3.2 2.9"
DISPLAY = "Year over year from March to April, CPI-median from {{P1|2.9}}% to {{P1|2.6}}%, CPI-trim from {{P1|3.2}}% to {{P1|2.9}}%."


class Repair(unittest.TestCase):
    def test_months(self):
        p = {
            "kind": "publisher_pdf",
            "edition": statcan_cpi.HOST + "/file.pdf",
            "text": HEADER + " " + ROWS,
        }

        def resolve(s=DISPLAY, q=(HEADER, ROWS), src=p):
            return statcan_cpi.annual_basis(src, "P1", "2.9", q, s)

        self.assertEqual(resolve(), HEADER)
        for s in (
            DISPLAY.replace("March to April", "April to March"),
            DISPLAY.replace("2.6", "2.9"),
            DISPLAY.replace("CPI-median", "CPI-trim"),
            DISPLAY.replace("%", " bp"),
            DISPLAY.replace("Year over year", "Month over month"),
            DISPLAY.replace("March to April", "March to April 2022"),
        ):
            self.assertIsNone(resolve(s), s)
        self.assertIsNone(resolve(q=[ROWS]))
        self.assertIsNone(resolve(q=[HEADER.replace("2023 2023", "2023 2024"), ROWS]))
        self.assertIsNone(resolve(src={**p, "text": p["text"] + " " + ROWS}))

    def test_typed_redundancy(self):
        vote = {
            "item": "R1",
            "grade": "direct",
            "witness": "Local quotation.",
            "reason": "Exact item.",
        }

        def parse(peer):
            return w.decode(
                json.dumps(
                    {
                        "checks": [vote, peer],
                        "unsupported_claims": [],
                        "missed_question_parts": [],
                    }
                ),
                w.Review,
                {"needs": {"R1": {}}},
            )

        self.assertEqual(len(parse(vote).checks), 1)
        for peer in (dict(vote, grade="wrong"), dict(vote, reason="Insufficient.")):
            with self.assertRaises(w.ModelContractError):
                parse(peer)

    def test_scoped_units(self):
        header = "millions of euros unless otherwise indicated) Q2 2024 Q3 2024 Total net sales 6,243 7,467"
        display = "If total net sales went from {{P1|6,243}} to {{P1|7,467}} million euros, demand could change."

        def get(s=display, src=header):
            return table_claims.scoped_header("P1", src, "6,243", [header], s)

        self.assertTrue(get())
        for s in (
            display.replace("million", "billion"),
            display.replace("euros", "dollars"),
            display.replace("total net sales", "earnings per share"),
            display.replace("7,467", "6,243"),
            display.replace("6,243", "-6,243"),
        ):
            self.assertIsNone(get(s))
        self.assertIsNone(get(src=header + " " + header))


class RevisionTests(unittest.TestCase):
    def call(self, mutate):
        task, docs = contract_demo.case()

        def reply(stage, prompt, limit, **opts):
            obj = json.loads(contract_demo.response(stage, prompt, limit))
            if mutate(stage, obj, json.loads(prompt["input"])) is False:
                return None
            return json.dumps(obj)

        return w.research(task, lambda jobs, cutoff: docs, reply, arm="adaptive")

    def test_partial_append_preserves_whole_proposition(self):
        def mutate(stage, obj, ctx):
            if stage == "lead.memo":
                obj["answers"][1]["claims"].pop()
            if stage == "review.initial":
                next(c for c in obj["checks"] if c["item"] == "R2")["grade"] = "partial"
            if stage == "lead.revise":
                self.assertIn("R2", ctx["locked_claims"])
                obj["answers"][1]["claims"].pop(0)
                obj["answers"][0]["claims"][0]["text"] = (
                    "Irrelevant material cannot replace the answer."
                )

        result = self.call(mutate)
        self.assertEqual(result["state"], "complete")
        self.assertIn("still unknown", w.release(result))
        self.assertIn("$27.5 billion", result["memo"])
        self.assertNotIn("Irrelevant", result["memo"])
        self.assertFalse(result["history"][1]["modifications"]["removed"])
        self.assertEqual(len(result["history"][1]["modifications"]["added"]), 1)

    def test_bad_edit_cannot_turn_anchor_into_negation(self):
        def mutate(stage, obj, ctx):
            if stage == "review.initial":
                next(c for c in obj["checks"] if c["item"] == "R2")["grade"] = "partial"
            if stage == "lead.revise":
                obj["answers"][1]["claims"][0]["text"] += " This is false."

        result = self.call(mutate)
        self.assertIn("preservation", result["reasons"])
        self.assertNotIn("This is false.", result["memo"])
        with self.assertRaises(ValueError):
            w.release(result)

    def test_optional_edit_never_skips_verification(self):
        def mutate(stage, obj, ctx):
            if stage == "review.initial":
                next(c for c in obj["checks"] if c["item"] == "R2")["grade"] = "partial"
            if stage == "lead.revise":
                return False

        result = self.call(mutate)
        self.assertEqual(result["state"], "qualified")
        self.assertEqual(len(result["history"]), 1)
        self.assertIn("Hulu", w.release(result))
        result["memo"] += "Changed."
        with self.assertRaises(ValueError):
            w.release(result)

    def test_unlocated_foreign_objection_cannot_license_edit(self):
        def mutate(stage, obj, ctx):
            if stage == "review.initial":
                next(c for c in obj["checks"] if c["item"] == "R2").update(
                    grade="wrong", witness=ctx["item_text"]["R1"][0]
                )
            if stage == "lead.revise":
                obj["answers"][1]["claims"][0]["text"] = (
                    "Remove the floor and make something else up."
                )

        result = self.call(mutate)
        self.assertNotIn("make something", result["memo"])
        self.assertIn("$27.5 billion", w.release(result))
        self.assertEqual(len(result["history"]), 2)

    def test_flip(self):
        from evaluations.financegym_v2.assurance import contradiction

        a = {
            "R3": [{"text": "Yes, on current orders."}],
            "alternative": [{"text": "If sales fall."}],
            "reversal": [{"text": "Lower demand would change my view."}],
        }
        b = {**a, "R3": [{"text": "No, based on cancellations."}]}
        self.assertEqual(
            contradiction(a, b, {"R3": "sales"}), ["alternative", "reversal"]
        )

    def test_one_sided_lead(self):
        def mutate(stage, obj, ctx):
            if stage == "forecast.analyze":
                obj["hypotheses"][0]["call"]["citations"][0]["quote"] = (
                    "Fabricated paragraph of evidence."
                )
            if stage == "lead.memo":
                self.assertEqual(ctx["forecast_notes_to_verify"], [])
                self.assertNotIn("Fabricated", str(ctx))
                self.assertEqual(
                    ctx["one_sided_leads_to_test_not_forecasts"][0]["role"],
                    "countercase",
                )

        result = self.call(mutate)
        self.assertEqual(result["forecast_checks"][0]["decision"], "one-sided lead")


class EvidenceTests(unittest.TestCase):
    def test_cma_routing_require_an_original_and_a_dated_snapshot(self):
        from dataclasses import replace
        from unittest.mock import patch

        from evaluations.financegym_v2 import cma_documents as c
        from evaluations.financegym_v2.evidence import Passage

        address = "https://www.gov.uk/government/news/a-merger"
        stamp = "20221204010101"
        url = "https://web.archive.org/web/" + stamp + "/" + address
        row = Passage(
            "A",
            url,
            url,
            "Gov",
            "2022-12-04",
            "wayback",
            "archived passage",
            "The CMA has blocked this merger.",
        )
        discovered = []

        def fetch(link, **kw):
            discovered.append(link)
            return b'<a href="https://bad.test/cma-cases/test">bad</a><a href="/cma-cases/a#outcome">case</a>'

        with (
            patch.object(c, "parse_article", return_value=("A", [row.text])),
            patch.object(c, "archived", return_value=None) as archive,
        ):
            self.assertEqual(
                c.documents([row], "CMA decision", "2022-12-03", fetch, {}), ([], {})
            )
            self.assertFalse(discovered)
            out, errors = c.documents([row], "CMA decision", "2022-12-04", fetch, {})
            self.assertEqual(len(errors), 1)
            self.assertTrue(c.release_paragraph(out[0], "2022-12-04"))
            self.assertFalse(
                c.release_paragraph(
                    replace(out[0], available="2022-12-03"), "2022-12-04"
                )
            )
            self.assertEqual(
                archive.call_args.args[1], "https://www.gov.uk/cma-cases/a"
            )
            self.assertEqual(len(discovered), 1)

    def test_dependencies_isolate_publisher_and_edition(self):
        from dataclasses import replace

        from evaluations.financegym_v2.dependencies import _pages
        from evaluations.financegym_v2.evidence import Passage

        url = "https://example.org/results.pdf"
        row = Passage(
            "A",
            url + "#page=1",
            url,
            "Co",
            "2022-12-04",
            "publisher_pdf",
            "p. 1",
            "An introductory passage.",
            ("An introductory passage.",),
        )
        other = replace(
            row,
            locator="p. 2",
            url=url + "#page=2",
            text="Income statement",
            page_views=("Income statement",),
        )
        for change in (
            {"available": "2022-12-06"},
            {"edition": "https://example.org/other.pdf"},
            {"publisher": "Other"},
            {"url": url + "#page=3"},
            {"title": "Other"},
            {"available": "2022-12-03"},
        ):
            self.assertFalse(
                _pages([replace(other, **change)], {"P1": row}, "2022-12-05")
            )
        self.assertTrue(_pages([other], {"P1": row}, "2022-12-05"))

    def test_wrong_calculation_scope(self):
        from evaluations.financegym_v2 import assurance as a

        q = "How far did growth in one segment offset the decline in another in dollars?"
        self.assertTrue(
            a.bridge_gap(q, [{"text": "Growth was $5m in 2021", "calculation_ids": []}])
        )
        self.assertIsNone(
            a.bridge_gap(
                q,
                [
                    {
                        "text": "The $5m gain partly offset the $7m fall.",
                        "calculation_ids": [],
                    }
                ],
            )
        )
        self.assertNotEqual(a.key({"unit": "basis points"}), a.key({"unit": "percent"}))

    def test_quoted_header_must_have_six_consecutive_dates(self):
        p = {
            "kind": "publisher_pdf",
            "edition": statcan_cpi.HOST + "/test",
            "text": HEADER + " " + ROWS,
        }
        correct = "November 2023 December 2023 January 2024 February 2024 March 2024 April 2024 year-over-year % change"
        for h, valid in [
            (HEADER, True),
            (correct, True),
            (correct.replace("December 2023", "December 2024"), False),
        ]:
            result = statcan_cpi.annual_basis(
                {**p, "text": h + " " + ROWS}, "P1", "2.6", [h, ROWS], DISPLAY
            )
            self.assertEqual(bool(result), valid)


class DecisionOrder(unittest.TestCase):
    def test_provisional_summary_and_prior_decision_do_not_displace_latest(self):
        from unittest.mock import patch

        from evaluations.financegym_v2 import cma_documents as c
        from evaluations.financegym_v2.evidence import Passage

        url = "https://web.archive.org/web/20211211000500/https://www.gov.uk/cma-cases/merger"
        row = Passage(
            "Case",
            url,
            url,
            "UK",
            "2021-12-11",
            "wayback",
            "archive",
            "Regulatory release",
        )
        labels = [
            "Summary of final report",
            "Summary of provisional findings",
            "Notice of possible remedies",
            "Summary of final report",
        ]
        b = "".join(
            f'<a href="https://assets.publishing.service.gov.uk/media/{"a" * 24}/{j}.pdf">{v}</a>'
            for j, v in enumerate(labels)
        ).encode()
        with patch.object(c, "fetch_attachment", return_value=[]) as fetch:
            c.documents(
                [row],
                "What did the CMA decide on a remedy?",
                "2021-12-12",
                lambda *args, **kw: b,
                {},
            )
            self.assertEqual(
                [arg.args[1].split("/")[-1] for arg in fetch.call_args_list],
                ["0.pdf", "3.pdf"],
            )

    def test_archive_does_not_reopen_a_volatile_capture(self):
        from evaluations.financegym_v2.cma_documents import capture_reader

        url = "https://web.archive.org/web/20211211000500id_/https://www.gov.uk/cma-cases/merger"
        reads = []

        def http(link, **kw):
            reads.append([link, kw])
            return b"ok"

        get = capture_reader(http)
        self.assertEqual(get(url), get(url, max_bytes=2500000))
        self.assertEqual(len(reads), 1)
        get(url, max_bytes=500)
        get(url.replace("11000500", "11000501"))
        capture_reader(http)(url)
        self.assertEqual(len(reads), 4)
