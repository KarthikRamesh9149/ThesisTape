"""Check the Canadian labour survey date boundary, exact subject and selection."""

from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluations.financegym_v2 import evidence, gateway, workflow
from evaluations.financegym_v2 import statcan_labour as lab
from scripts.disney_hulu_case import CaseError

QUESTION = "Has Canada's May 2024 labour market weakened?"
URL = "https://www150.statcan.gc.ca/n1/daily-quotidien/240607/dq240607a-eng.pdf"
CUTOFF = "2024-06-10"
TEXT = "Labour Force Survey, May 2024. The unemployment rate was 6.1% in May."
COVER = evidence.Passage(
    "Monthly release",
    URL,
    URL,
    "Statistics Canada",
    "2024-06-07",
    "publisher_pdf",
    "p. 1",
    TEXT,
)


class MonthlyEvidence(TestCase):
    def test_prospective_dates_and_exact_month(self):
        self.assertTrue(lab.relevant(QUESTION))
        self.assertFalse(lab.relevant("How many private jobs were added in Italy?"))
        self.assertFalse(lab.relevant("How does Canada's monetary policy work?"))
        dates = lab.release_groups(QUESTION, date(2024, 6, 10))
        self.assertEqual(dates[0][0], (2024, 5))
        self.assertIn(URL, dates[0][1])
        self.assertNotIn(URL, str(lab.release_groups(QUESTION, date(2024, 6, 6))))
        self.assertFalse(lab.release_groups(QUESTION, date(2024, 5, 31)))
        self.assertEqual(lab.cover_period([COVER]), (2024, 5))
        self.assertIsNone(lab.cover_period([replace(COVER, locator="p. 2")]))
        self.assertIsNone(
            lab.cover_period([replace(COVER, text="Consumer Price Index, May 2024")])
        )

    def test_search_keeps_correct_headline_and_omits_later_vintages(self):
        bad = [
            replace(COVER, available="2024-06-11"),
            replace(COVER, text=TEXT.replace("May", "April")),
            replace(COVER, edition="https://example.org/other"),
            replace(COVER, publisher="Unverified"),
        ]
        self.assertEqual(
            list(
                lab.cover_evidence([*bad, COVER], date.fromisoformat(CUTOFF), QUESTION)
            ),
            [COVER],
        )
        self.assertEqual(
            list(lab.cover_evidence(bad, date.fromisoformat(CUTOFF), QUESTION)), []
        )
        self.assertEqual(
            list(evidence.find_primary({}, [COVER], QUESTION, CUTOFF).values()), [COVER]
        )
        self.assertFalse(evidence.find_primary({}, [COVER], QUESTION, "2024-06-06"))
        self.assertFalse(evidence.find_primary({}, [COVER], QUESTION, CUTOFF, chars=15))

    def test_date_guard_active_before_fetch_and_during_replay(self):
        calls = []

        def get(url, *, max_bytes):
            calls.append(url)
            self.assertEqual(url, URL)
            return b"fixture"

        task = workflow.Task(QUESTION, CUTOFF)
        with (
            TemporaryDirectory() as d,
            patch.object(gateway, "pdf_passages", return_value=[COVER]),
        ):
            g = gateway.PublicGateway(task, Path(d), None, http=get)
            self.assertEqual(g._labour(CUTOFF), ([COVER], {}))
            self.assertEqual(len(calls), 1)
            again = gateway.PublicGateway(task, Path(d), None, http=get)
            self.assertEqual(again._labour(CUTOFF), ([COVER], {}))
            self.assertEqual(len(calls), 1)
            with (
                patch.object(
                    gateway,
                    "pdf_passages",
                    return_value=[
                        replace(COVER, text="Labour Force Survey, April 2024")
                    ],
                ),
                self.assertRaises(CaseError),
            ):
                gateway.PublicGateway(task, Path(d), None, http=get)._labour(CUTOFF)
            self.assertEqual(len(calls), 1)

    def test_decision_requires_named_question_month(self):
        q = "After the May decision, is a cut likely in June?"
        for text in (
            "At the {{Q|June}} FOMC decision",
            "The June policy decision",
            "June decision",
        ):
            self.assertTrue(workflow.named_decision(text, q))
        for text in (
            "July FOMC decision",
            "A decision is expected",
            "June was weak",
            "Monitor future action",
        ):
            self.assertFalse(workflow.named_decision(text, q))
