"""Segment profitability must retain its own period, denominator and qualifiers."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evaluations.financegym_v2 import calculations, evidence, issuer_events, ownership
from evaluations.financegym_v2 import workflow as w
from scripts.disney_hulu_case import CaseError
from tests.test_financegym_announcements import DAY, EXHIBIT, PARENT, ROW, registry

QUESTION = (
    "Compare first-quarter margins for Acorn's Marine and industrial tools businesses."
)
CAPTION = "(in millions; except percentages; unaudited)"
NOTE = (
    'The company reports two reportable segments: Marine and industrial tools ("IT"). '
    "In the table above, total segment earnings exclude corporate charges."
)
ROWS = [
    "Three Months Ended",
    "March 31, 2023 March 31, 2022",
    "Net revenue:",
    "Marine $ 500 $ 600",
    "IT 800 700",
    "Total net revenue $ 1,300 $ 1,300",
    "Gross profit:",
    "Marine $ (20) $ 60",
    "IT 160 70",
    "Total gross profit for segments 140 130",
    "Unallocated charges (8) (7)",
    "Consolidated gross profit $ 132 $ 123",
    "Gross margin:",
    "Marine (4.0) % 10.0 %",
    "IT 20.0 % 10.0 %",
    "Total gross margin for segments 10.8 % 10.0 %",
    "Consolidated gross margin 10.2 % 9.5 %",
]
SCHEDULE = (
    "<p>Acorn Reports Fiscal First Quarter 2023 Results</p>"
    f"<p>Operating Segment Results {CAPTION}</p><table>"
    + "".join("<tr><td>" + s + "</td></tr>" for s in ROWS)
    + f"</table><p>{NOTE}</p>"
)
DOC = EXHIBIT.replace(b"</body>", SCHEDULE.encode() + b"</body>")


def schedules(body=SCHEDULE, question=QUESTION, **kwargs):
    return issuer_events.segment_sections(
        "<html><body>" + body + "</body></html>", question, available=DAY, **kwargs
    )


class MetricFirstSegments(TestCase):
    def test_local_basis_labels_alias_and_comparators_survive_as_one_excerpt(self):
        self.assertFalse(schedules(version=14))
        [text] = schedules()
        self.assertEqual(text, " | ".join([CAPTION, *ROWS, NOTE]))
        self.assertEqual(
            schedules(question=QUESTION.replace("industrial tools", "IT")), [text]
        )
        unrelated = "<table><tr><td>Next disclosure</td></tr></table>"
        self.assertEqual(schedules(SCHEDULE + unrelated), [text])

    def test_wrong_period_scope_basis_or_columns_prevent_an_inferred_match(self):
        for old, new in (
            ("First Quarter 2023", "Second Quarter 2023"),
            ("March 31, 2023", "June 30, 2023"),
            ("March 31, 2022", "December 31, 2022"),
            ("March 31, 2023", "February 31, 2023"),
            ("Three Months Ended", "Nine Months Ended"),
            ("Gross margin:", "Six Months Ended</td></tr><tr><td>Gross margin:"),
            ("Gross profit:", "In thousands</td></tr><tr><td>Gross profit:"),
            ("Marine (4.0) %", "Aviation (4.0) %"),
            ("IT 20.0 %", "IT 20.0"),
            ("IT 160 70", "IT 160 70 80"),
            ("IT 800 700", "IT 8,00 700"),
            ("IT 800 700", "ITS 800 700"),
            (CAPTION, ""),
            (CAPTION, CAPTION + "<table><tr><td>Another table</td></tr></table>"),
            (NOTE, ""),
            ('industrial tools ("IT")', 'industrial textiles ("IT")'),
        ):
            with self.subTest(old=old, new=new):
                self.assertFalse(schedules(SCHEDULE.replace(old, new)))
        for question in (
            QUESTION.replace("first-quarter", "second-quarter"),
            QUESTION.replace("first-quarter", "Q1 2022"),
            QUESTION.replace("industrial tools", "industrial textiles"),
            QUESTION.replace("industrial tools", "it"),
            QUESTION.replace("Marine", "Submarine"),
            QUESTION.replace("margins", "shipments"),
        ):
            self.assertFalse(schedules(question=question))

    def test_versioned_sec_replay_and_signed_calculation(self):
        prefix = issuer_events.identity(ROW, DAY)[0]
        pages = {
            ownership.SUBMISSIONS + "CIK0000000701.json": registry(ROW),
            prefix + "q.htm": PARENT,
            prefix + "x.htm": DOC,
        }

        def fetch(url, *, max_bytes):
            self.assertLess(len(pages[url]), max_bytes)
            return pages[url]

        with TemporaryDirectory() as directory:
            folder = Path(directory)
            rows, status = issuer_events.search(
                "701", QUESTION, DAY, fetch, fetch, folder
            )
            self.assertEqual(status["statement_version"], 15)
            issuer_events.verify(rows, [status], DAY, folder, QUESTION)
            prior = {**status, "statement_version": 14}
            legacy = issuer_events.excerpts(
                DOC, PARENT, ROW, DAY, "x.htm", QUESTION, version=14
            )
            issuer_events.verify(legacy, [prior], DAY, folder, QUESTION)
            [p] = [r for r in rows if r not in legacy]
            self.assertIn(p, evidence.find_primary({}, rows, QUESTION, DAY).values())
            self.assertFalse(evidence.find_primary({}, rows, QUESTION, "2023-05-08"))
            for bad, proof, end in (
                (rows, prior, DAY),
                (legacy, status, DAY),
                (rows, status, "2023-05-08"),
                (
                    [replace(r, text=r.text.replace("(4.0)", "4.0")) for r in rows],
                    status,
                    DAY,
                ),
            ):
                with self.assertRaises(CaseError):
                    issuer_events.verify(bad, [proof], end, folder, QUESTION)
        inputs = {"P1": p.public()}
        operation = {
            "operator": "subtract",
            "metric": "Margin gap",
            "unit": "percentage points",
            "left": "P1:20.0",
            "right": "P1:(4.0)",
        }
        plan = calculations.Plan.model_validate({"operations": [operation]})
        result, errors = calculations.compile_plan(plan.operations, inputs, None)
        self.assertFalse(errors)
        self.assertEqual(result["C1"]["value"], "24.0")
        claim = w.Claim(
            mode="fact",
            text="IT earned {{P1|20.0 %}} versus {{P1|(4.0) %}} for Marine, a gap of {{C1}} percentage points.",
            citations=[
                {"passage": "P1", "quote": " | ".join(ROWS[:2])},
                {"passage": "P1", "quote": " | ".join(ROWS[12:15])},
            ],
        )
        self.assertIn(
            "24", w.compile_claim(claim, w.Task(QUESTION, DAY), inputs, result)["text"]
        )
