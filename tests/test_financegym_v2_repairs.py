"""Offline regression tests for retrieving a decisive passage and using it in a forecast."""

import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from evaluations.financegym_v2 import (
    calculations,
    evidence,
    forecasting,
    gateway,
    publisher_search,
)
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo as demo
from evaluations.financegym_v2.filing_pages import statement_rows
from evaluations.financegym_v2.web_session import WebSession
from scripts.research_desk_agent import Search


class FilingRepairTests(unittest.TestCase):
    def test_missing_parent_income_row_is_literal_and_bound_to_the_same_statement(self):
        from evaluations.financegym_v2.filing_pages import missing_formula_rows

        _, case = demo.case()
        top = replace(
            case[0],
            kind="publisher_pdf",
            locator="p. 5",
            text="Consolidated Statements of Operations. Revenue $ 100 $ 200 $ 300. Net income from continuing operations $ 11 $ 13 $ 16.",
        )
        bottom = replace(
            top,
            text="Net income attributable to Example shareholders $ 10 $ 20 $ 45. Continuing operations followed.",
        )
        other = replace(bottom, locator="p. 9", text=bottom.text.replace("45", "450"))
        found = missing_formula_rows(
            [top],
            [bottom, other],
            "What was the three-year average net profit margin?",
            300,
        )
        self.assertEqual(
            [p.text for p in found],
            ["Net income attributable to Example shareholders $ 10 $ 20 $ 45"],
        )
        self.assertEqual(found[0].locator, "p. 5")
        self.assertFalse(
            missing_formula_rows([top, *found], [bottom], "net profit margin", 300)
        )

    def test_period_mean_uses_verified_operands_and_rounds_only_the_display(self):
        raw = [
            {
                "operator": "ratio_percent",
                "metric": "Net margin",
                "unit": "percent",
                "left": f"P1:{n}",
                "right": f"P2:{d}",
            }
            for n, d in [("10", "110"), ("11", "120"), ("12", "130")]
        ]
        raw.append(
            {"operator": "mean", "metric": "Mean margin", "inputs": ["C1", "C2", "C3"]}
        )
        packet = {
            "P1": {"text": "Total earnings 10 11 12"},
            "P2": {"text": "Revenue 110 120 130"},
        }

        def compile(entries):
            return calculations.compile_plan(
                calculations.Plan.model_validate({"operations": entries}).operations,
                packet,
                None,
            )

        values, errors = compile(raw)
        self.assertFalse(errors)
        self.assertEqual(values["C4"]["evidence_ids"], ["P1", "P2"])
        self.assertEqual(
            calculations.dependencies(["C4"], values), ["C1", "C2", "C3", "C4"]
        )
        self.assertEqual(
            calculations.for_display("Round to one decimal place.", values)["C4"][
                "value"
            ],
            "9.2",
        )
        self.assertNotEqual(values["C4"]["value"], "9.2")
        for options in (["C1", "C1"], ["C3", "C5"]):
            self.assertIn("C4", compile([*raw[:3], {**raw[3], "inputs": options}])[1])
        self.assertIn(
            "C4", compile([raw[0], {**raw[1], "unit": "dollars"}, *raw[2:]])[1]
        )
        self.assertIn("C4", compile([{**raw[0], "left": "P1:999"}, *raw[1:]])[1])

    def test_statement_rows_reach_table_instead_of_contents_and_preserve_budget(self):
        sample = evidence.Passage(
            "Company annual report",
            "",
            "https://issuer.test/annual.pdf",
            "Company",
            "2022-12-01",
            "publisher_pdf",
            "",
            "",
        )

        def page(i, text):
            return replace(
                sample, locator=f"p. {i}", url=sample.edition + f"#page={i}", text=text
            )

        rows = [
            page(
                i,
                f"Net margin business discussion and product distribution for business line {i}.",
            )
            for i in range(1, 26)
        ]
        rows[0] = page(
            1,
            "Contents: Consolidated Statements of Operations 17, Consolidated Balance Sheets 18, Consolidated Cash Flows 19.",
        )
        rows[16] = page(
            17,
            "Consolidated Statements of Operations 2022 2021 2020 Net sales 900 800 700 Cost of sales 600 500 400 Operating income 300 250 200 Income tax 30 25 20 Net income 270 225 180",
        )
        q = ["What was average net profit margin?"]
        self.assertEqual(statement_rows(rows, q, 2), [16])
        result = evidence.select(rows, q, sample.available, limit=4, chars=330)
        self.assertTrue(
            any(
                p.locator == "p. 17" and "Net income 270" in p.text
                for p in result.values()
            )
        )
        self.assertLessEqual(sum(len(p.text) for p in result.values()), 330)
        self.assertEqual(
            result,
            evidence.select(reversed(rows), q, sample.available, limit=4, chars=330),
        )
        self.assertEqual(
            statement_rows(
                [*rows, replace(rows[3], edition="https://other.test/report.pdf")],
                ["mine extension and cost outlook", "quarterly revenue"],
                2,
            ),
            [],
        )


class SearchRepairTests(unittest.TestCase):
    def test_blank_index_fed_fallback_respects_named_month_and_cutoff(self):
        host = "www.federalreserve.gov"
        task = "What was the November 2023 FOMC rate decision?"
        urls = publisher_search.calendar_urls(host, task, date(2024, 1, 10))
        self.assertTrue(any("20231101" in url for url in urls))
        self.assertTrue(all("202311" in url for url in urls))
        self.assertEqual(
            publisher_search.calendar_urls(host, task, date(2023, 10, 30)), []
        )
        self.assertTrue(
            all(
                gateway.direct_edition(url, "2023-11-07")
                for url in publisher_search.calendar_urls(host, task, date(2023, 11, 7))
            )
        )

    def test_capture_boundaries_and_publisher_series(self):
        end = date(2024, 2, 7)
        host, path = "www.nintendo.co.jp", "/ir/pdf/"
        historical = "https://" + host + path + "2024/240206e.pdf"

        def http(url, **opts):
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["to"], ["20240207235959"])
            return json.dumps(
                [
                    ["timestamp", "original"],
                    ["20240206120000", historical],
                    ["20240208000000", historical.replace("6e", "7e")],
                    ["20240206120000", historical.replace(host, host + ":8080")],
                    ["20240206120000", "https://other.test/doc"],
                ]
            ).encode()

        self.assertEqual(
            publisher_search.archived_links(http, host, path, end), [historical]
        )
        leads = publisher_search.calendar_urls(
            host, "Nintendo financial results February 9, 2024", end
        )
        self.assertIn(historical, leads)
        self.assertTrue(
            all(gateway.direct_edition(url, end.isoformat()) for url in leads)
        )

    def test_bea_embargo_day_cannot_be_supplied_by_future_schedule(self):
        url = "https://www.bea.gov/sites/default/files/2024-07/gdp2q24-adv.pdf"
        raw = b"%PDF- header supplied by validated public publisher"
        self.assertIsNone(gateway.direct_edition(url, "2024-07-26"))
        self.assertIsNone(gateway.bea_lead(url, "2024-06-30"))
        with patch.object(gateway, "PdfReader") as reader:
            page = Mock()
            reader.return_value.pages = [page]
            page.extract_text.return_value = "EMBARGOED UNTIL RELEASE AT 8:30 a.m. EDT, Thursday, July 25, 2024. Gross Domestic Product. Next release August 29, 2024."
            self.assertIsNone(gateway.direct_edition(url, "2024-07-24", raw))
            row = gateway.direct_edition(url, "2024-07-26", raw)
            self.assertEqual(row["available"], "2024-07-25")
            page.extract_text.return_value = (
                "Gross Domestic Product. Next release July 25, 2024."
            )
            self.assertIsNone(gateway.direct_edition(url, "2024-07-26", raw))

    def test_issuer_throttle_stops_remaining_date_lookups(self):
        task = w.Task("How did Nintendo operating profit change?", "2024-02-07")
        job = Search(query=task.question, titles=[], filing_terms="")
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(gateway, "candidates", return_value=[]),
        ):
            proxy = gateway.PublicGateway(task, Path(d), Path(d), http=Mock())
            proxy.publisher_http = Mock(
                side_effect=HTTPError(
                    "https://www.nintendo.co.jp", 429, "slow", {}, None
                )
            )
            result = proxy._publisher_record(job, {"sources": []}, task.cutoff)
            self.assertEqual(proxy.publisher_http.call_count, 1)
            self.assertEqual(result["failures"]["www.nintendo.co.jp"], 429)
            self.assertFalse(result["entries"])

    def test_web_session_excludes_future_contents_before_committing_a_search(self):
        task, original = demo.case()
        with tempfile.TemporaryDirectory() as d:
            client = WebSession(task, Path(d))
            record = {"ticket": task.public(), "corpus_sha256": client.policy}
            proxy = Mock(
                return_value=[
                    replace(
                        original[0], available="2025-01-01", text="future reference"
                    )
                ]
            )
            proxy.health = []
            client.gateway = proxy
            save = Mock()
            with self.assertRaisesRegex(ValueError, "Ineligible"):
                client.bind(record, save)(
                    [Search(query=task.question, titles=[], filing_terms="")],
                    task.cutoff,
                )
            save.assert_not_called()
            self.assertNotIn("web_receipts", record)
            self.assertEqual(list(Path(d).iterdir()), [])


class ForecastRepairTests(unittest.TestCase):
    def test_grade_primary_outcome_separately_from_condition_drivers_and_alternatives(
        self,
    ):
        task = w.Task(
            "At the next release, would you expect margins to rise or fall?",
            "2024-01-01",
        )
        need = SimpleNamespace(anchor=task.question, question=task.question)
        blocks = {
            "R1": [
                {"text": "If costs ease, margins could rise because input prices fall."}
            ],
            "base_case": [{"text": "Margins could rise while demand stays flat."}],
            "alternative": [{"text": "Margins could fall because unit costs rise."}],
        }
        self.assertFalse(forecasting.diagnostic(task, {"R1": need}, blocks))
        blocks["alternative"] = [{"text": "Margins could rise."}]
        self.assertIn("alternative", forecasting.diagnostic(task, {"R1": need}, blocks))
        blocks["base_case"] = [{"text": "Margins could rise or fall."}]
        self.assertIn("base_case", forecasting.diagnostic(task, {"R1": need}, blocks))
        self.assertFalse(
            forecasting.targets(
                {
                    "r": SimpleNamespace(
                        anchor="what did Disney pay", question="What payment was due?"
                    )
                }
            )
        )
        self.assertIn(
            "r",
            forecasting.targets(
                {
                    "r": SimpleNamespace(
                        anchor="how has the outlook for Canadian domestic demand shifted",
                        question="What would this mean for households?",
                    )
                }
            ),
        )

    def test_specialist_must_use_real_witnesses_before_writer_sees_hypotheses(self):
        task, library = demo.case()
        received = {}

        def ask(stage, prompt, limit):
            raw = demo.response(stage, prompt, limit)
            obj = json.loads(raw)
            if stage == "forecast.analyze":
                clean = obj["hypotheses"][0]
                other = json.loads(json.dumps(clean))
                other["countercase"]["citations"][0]["quote"] = (
                    "missing passage from the future"
                )
                obj["hypotheses"] = [other, clean]
            if stage == "lead.memo":
                received.update(json.loads(prompt["input"]))
            return json.dumps(obj)

        result = w.research(task, lambda jobs, cutoff: library, ask, arm="team")
        self.assertEqual(result["state"], "complete")
        self.assertEqual(len(received["forecast_notes_to_verify"]), 1)
        self.assertNotIn("missing passage", str(received))
