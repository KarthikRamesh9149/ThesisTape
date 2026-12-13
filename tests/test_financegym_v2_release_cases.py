"""Release regressions reduced from the first paired pilot. No network or model calls."""

import json
import unittest

from evaluations.financegym_v2 import forecasting, workflow
from evaluations.financegym_v2.evaluator import contract_demo


class ReleaseCases(unittest.TestCase):
    task = workflow.Task(
        "What did the release report and how might the next estimate change?",
        "2024-09-19",
    )

    def test_comparator_relative_to_published_baseline(self):
        f = forecasting.main_directions
        anchor = "Relative to the advance headline, give a conditional direction for the second estimate."
        self.assertEqual(
            f(
                "Lean slightly below the 4.9 percent annualized advance estimate for the second estimate if inventories are revised down.",
                anchor,
            ),
            {"lower"},
        )
        self.assertEqual(
            f(
                "The second estimate could come in above the advance headline if demand surprises.",
                anchor,
            ),
            {"higher"},
        )
        self.assertFalse(
            f(
                "The second estimate is uncertain if consumption is above the previous estimate.",
                anchor,
            )
        )
        self.assertFalse(
            f(
                "I do not expect the second estimate to come in below the advance headline.",
                anchor,
            )
        )
        self.assertFalse(
            f("The committee has a scheduled meeting if inflation is above target.")
        )
        self.assertFalse(
            f(
                "GDP could come in above the advance headline because the committee considers the target range appropriate.",
                "direction of the target range",
            )
        )

    def test_as_of_prefix_and_primary_forecast_remain_directional(self):
        q = "State the direction of the target range at the next meeting."
        base = "As of 2024-09-19, if inflation continues to ease and hiring stays subdued, the FOMC is most likely to lower the federal funds target range at its next scheduled decision."
        alt = "If inflation accelerates, the FOMC could hold the target range steady at its next scheduled decision."
        self.assertEqual(forecasting.main_directions(base, q), {"lower"})
        self.assertEqual(forecasting.main_directions(alt, q), {"within"})
        self.assertEqual(
            forecasting.main_directions(
                "The FOMC is more likely to lower the range than to hold or raise it.",
                q,
            ),
            {"lower"},
        )
        self.assertEqual(
            forecasting.main_directions("The FOMC could cut or hold.", q),
            {"lower", "within"},
        )
        self.assertEqual(
            forecasting.main_directions(
                "If disinflation stalls, the FOMC would be more likely to keep the target range at its current level. "
                "The inflation risk of another cut would weigh more heavily.",
                q,
            ),
            {"within"},
        )
        self.assertFalse(
            forecasting.main_directions(
                "As of 2024-09-19, if inflation rises, the FOMC will reconsider at its meeting.",
                q,
            )
        )

    @staticmethod
    def page(text, page=2, edition="https://issuer.example/earnings.pdf"):
        return {
            "edition": edition,
            "url": f"{edition}#page={page}",
            "locator": f"p. {page}",
            "text": text,
        }

    def check(self, amount, quote, pages, refs=()):
        citations = [{"passage": "P1", "quote": quote}] + list(refs)
        c = workflow.Claim(mode="fact", text=amount, citations=citations)
        return workflow.compile_claim(c, self.task, pages, {})

    def test_printed_financial_row_binds_exact_same_page_declaration(self):
        row = "Insurance-underwriting ........ $ 2,263 $ 1,247 $ 4,861 $ 2,158"
        title = "Dollar amounts are in millions, except for per share amounts."
        pages = {"P1": self.page(row), "P2": self.page(title)}
        claim = "Insurance underwriting contributed {{P1|2,263}} million dollars."
        result = self.check(claim, row, pages)
        self.assertIn("2,263 million dollars", result["text"])
        self.assertIn(
            {"passage": "P2", "quote": title.rstrip(".")}, result["citations"]
        )
        self.assertEqual(result["pids"], ["P1", "P2"])
        for different in (
            claim.replace("million", "billion"),
            claim.replace("dollars", "yen"),
            claim.replace("2,263", "2,264"),
        ):
            with self.subTest(different=different), self.assertRaises(ValueError):
                self.check(different, row, pages)
        for header in (
            self.page(title, page=3),
            self.page(title, edition="https://other.example/r.pdf"),
            self.page("Another investment was worth a million dollars."),
        ):
            with self.subTest(header=header), self.assertRaises(ValueError):
                self.check(claim, row, {**pages, "P2": header})
        conflict = self.page("Tax figures are in thousands.")
        for entries in (
            (("P2", pages["P2"]), ("P3", conflict)),
            (("P3", conflict), ("P2", pages["P2"])),
        ):
            with self.assertRaises(ValueError):
                self.check(claim, row, {"P1": pages["P1"], **dict(entries)})
        eps = "Net earnings per average equivalent Class A Share ........ $ 21,122 $ 24,775"
        for refs in ([], [{"passage": "P2", "quote": title}]):
            with self.assertRaises(ValueError):
                self.check(
                    "Earnings were {{P1|21,122}} million dollars per share.",
                    eps,
                    {**pages, "P1": self.page(eps)},
                    refs,
                )

    def test_percent_change_and_contribution_sections_cannot_exchange_units(self):
        headline = "1 Gross domestic product 4.2 2.1 4.9 1"
        consumption = "2 Personal consumption expenditures 1.05 0.79 2.54 0.55 2.69 2"
        inventories = "40 Change in private inventories -2.22 0.00 1.32 40"
        pages = {
            "P1": self.page(
                f"Percent change at annual rate:\n{headline}\nPercentage points at annual rates:\n{consumption}\n{inventories}"
            )
        }
        for row, figure, correct, wrong in (
            (consumption, "2.69", "percentage points", "percent"),
            (inventories, "1.32", "percentage points", "percent"),
            (headline, "4.9", "percent", "percentage points"),
        ):
            with self.subTest(row=row):
                result = self.check(
                    "The release reported {{P1|" + figure + "}} " + correct + ".",
                    row,
                    pages,
                )
                self.assertIn(figure + " " + correct, result["text"])
                with self.assertRaises(ValueError):
                    self.check(
                        "The release reported {{P1|" + figure + "}} " + wrong + ".",
                        row,
                        pages,
                    )
        with self.assertRaises(ValueError):
            self.check(
                "The release reported {{P1|2.69}} percentage points.",
                consumption,
                {
                    "P1": self.page(consumption),
                    "P2": self.page("Percentage points at annual rates:"),
                },
            )

    def test_format_retry_preserves_every_original_passage_and_locator(self):
        _, docs = contract_demo.case()
        passages = {f"P{i}": p.public() for i, p in enumerate(docs, 1)}
        seen = []

        def ask(stage, prompt, limit):
            payload = json.loads(prompt["input"])
            seen.append(stage)
            original = {}
            for key, row in payload["passages"].items():
                source = payload["source_documents"][row["doc"]]
                recovered = {
                    **source,
                    **{k: v for k, v in row.items() if k not in {"doc", "url_suffix"}},
                }
                if "url_suffix" in row:
                    recovered["url"] = source["edition"] + row["url_suffix"]
                original[key] = recovered
            self.assertEqual(original, passages)
            return "{" if len(seen) == 1 else '{"open_pages":[],"searches":[]}'

        workflow.request(
            "research.evidence",
            "test-model",
            "Find evidence.",
            {"passages": passages},
            workflow.Research,
            400,
            ask,
        )
        self.assertEqual(seen, ["research.evidence", "research.evidence.format"])

    def test_compact_outlook_patch_preserves_approved_components(self):
        task, docs = contract_demo.case()
        seen = []

        def ask(stage, prompt, limit):
            data = json.loads(contract_demo.response(stage, prompt, limit))
            if stage == "review.initial":
                next(c for c in data["checks"] if c["item"] == "horizon")["grade"] = (
                    "partial"
                )
            if stage == "lead.revise":
                seen.append(prompt["text"]["format"]["name"])
                data["answers"] = []
                data["outlook"] = {
                    k: value if k == "horizon" else None
                    for k, value in data["outlook"].items()
                }
            return json.dumps(data)

        result = workflow.research(task, lambda jobs, cutoff: docs, ask)
        self.assertEqual(seen, ["RepairDraft"])
        self.assertEqual(result["state"], "complete")
        self.assertIn("What would change the view", workflow.release(result))

    def test_already_assigned_failed_clause_has_to_change_without_replanning(self):
        task, docs = contract_demo.case()
        stages = []

        def ask(stage, prompt, limit):
            stages.append(stage)
            data = json.loads(contract_demo.response(stage, prompt, limit))
            if stage == "review.initial":
                data["checks"][1]["grade"] = "partial"
                data["missed_question_parts"] = [contract_demo.ANCHORS[1]]
            return json.dumps(data)

        result = workflow.research(task, lambda jobs, cutoff: docs, ask)
        self.assertNotIn("orchestrator.additions", stages)
        self.assertIn("lead.revise", stages)
        self.assertIn(contract_demo.ANCHORS[1], result["reasons"]["omitted"])
        self.assertEqual(result["state"], "withheld")

    def test_reviewer_cannot_create_a_new_obligation_from_a_planner_gloss(self):
        task, docs = contract_demo.case()
        extra = "When was the follow-up assessment scheduled"
        for source in ("planner", "reviewer"):
            stages = []

            def ask(stage, prompt, limit, *, source=source, stages=stages):
                stages.append(stage)
                self.assertNotEqual(stage, "orchestrator.additions")
                data = json.loads(contract_demo.response(stage, prompt, limit))
                if stage == "orchestrator.plan" and source == "planner":
                    data["needs"][1]["question"] = (
                        extra + ", and what changes the amount?"
                    )
                if stage == "review.initial":
                    data["checks"][1]["grade"] = "partial"
                    data["missed_question_parts"] = [extra]
                return json.dumps(data)

            with self.subTest(source=source):
                result = workflow.research(task, lambda jobs, cutoff: docs, ask)
                self.assertIn("review.recheck", stages)
                self.assertEqual(result["state"], "withheld")
                self.assertIn(extra, result["reasons"]["omitted"])

    def test_next_assessment_does_not_itself_request_a_calendar_date(self):
        anchor = "Will rates rise at the next scheduled assessment"
        need = workflow.Need(
            anchor=anchor,
            question="When was the next scheduled assessment, and will rates rise?",
            search=workflow.core.Search(
                query="next scheduled policy assessment",
                titles=["Central bank"],
                filing_terms="",
            ),
        )
        chosen = workflow.forecast_scope(anchor + ", and why?", need)
        self.assertEqual(chosen.question, anchor)
        self.assertEqual(chosen.search, need.search)
        for q in (
            "On what date is it? ",
            "When is the decision? ",
            "Give its deadline. ",
        ):
            self.assertEqual(workflow.forecast_scope(q + anchor + "?", need), need)
