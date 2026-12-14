"""Exact reporting dates must come from a common dated source context."""

import unittest

from evaluations.financegym_v2 import workflow as w


class PrintedQuarterEnd(unittest.TestCase):
    fact = "For the three months ended September 28, volume rose {{P1|7%}} versus the prior year."
    question = "What explains growth in the September quarter 2024 results?"
    header = "Three Months Ended | September 28, September 28, | (in millions) 2024 2023 % Change | Sales $120 $100"
    url = "https://www.sec.gov/Archives/edgar/data/12345/000123456724000004/"

    def render(
        self,
        *,
        text=None,
        header=None,
        question=None,
        mode="fact",
        date="2024-09-28",
        table_url=None,
        filing=None,
        table=None,
        omit_table=False,
        quote=None,
    ):
        narrative = "Volume rose 7% against the prior year."
        heading = header or self.header
        sources = {
            "P1": {
                "kind": "sec_filing",
                "url": self.url + "accounts.htm",
                "available": "2024-10-22",
                "locator": "Financial statements for period ended " + date,
                "text": narrative,
            },
            "P2": {
                "kind": "sec_current_report",
                "url": table_url or self.url + "release.htm",
                "available": "2024-10-17",
                "locator": "EX-99.1 table",
                "text": heading,
            },
        }
        sources["P1"].update(filing or {})
        sources["P2"].update(table or {})
        refs = [w.core.Ref(passage="P1", quote=narrative)]
        if not omit_table:
            refs.append(w.core.Ref(passage="P2", quote=quote or heading))
        claim = w.Claim(mode=mode, text=text or self.fact, citations=refs)
        return w.compile_claim(
            claim, w.Task(question or self.question, "2024-10-23"), sources, {}
        )

    def test_verified_non_month_end_and_repeated_headings_keep_original_prose(self):
        expected = self.fact.replace("{{P1|7%}}", "7%")
        for header in (
            self.header,
            self.header.replace(
                "Three Months Ended", "Three Months Ended Three Months Ended"
            ),
        ):
            with self.subTest(header=header):
                out = self.render(header=header)
                self.assertEqual(out["text"], expected)
                self.assertEqual(out["pids"], ["P1", "P2"])
                self.assertEqual(out["citations"][1]["quote"], header)

    def test_no_inference_from_a_timestamp_a_different_issuer_or_a_different_period(
        self,
    ):
        for changed in (
            {"text": self.fact.replace("28", "27")},
            {"date": "2024-09-29"},
            {"date": "2023-09-28"},
            {"question": "What explains growth in the December quarter 2024 results?"},
            {"question": self.question + " Compare it to 2022."},
            {"table_url": self.url.replace("/12345/", "/9999/") + "other.htm"},
            {"table": {"kind": "wayback"}},
            {"table": {"available": "2024-10-24"}},
            {"table": {"available": "2024-09-21"}},
            {"filing": {"available": "2024-10-24"}},
            {"filing": {"locator": "Document dated 2024-09-28"}},
            {"omit_table": True},
            {"quote": "Sales $120 $100"},
            {"mode": "conditional"},
            {"header": self.header.replace("Three", "Six")},
            {"header": self.header.replace("2024 2023", "2023 2022")},
            {"header": self.header.replace("28,", "29,", 1)},
            {"header": self.header.replace("28,", "280,")},
            {"header": self.header.replace("28,", "28.5,")},
            {"header": "Six Months Ended " + self.header, "quote": self.header},
            {"header": self.header + " | " + self.header, "quote": self.header},
            {
                "header": "September 28, | (in millions) 2024 2023 % Change | Sales $120 $100"
            },
            {
                "header": "Six Months Ended Three Months Ended | September 28, | 2024 2023 | Sales $120 $100"
            },
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.render(**changed)

    def test_other_values_and_directions_still_require_their_own_evidence(self):
        for text in (
            self.fact.replace("rose", "fell"),
            self.fact.replace("7%", "9%"),
            self.fact.replace("{{P1|7%}}", "7%"),
            self.fact.replace("28,", "28%,"),
            self.fact.replace("28,", "28, 2023,"),
            self.fact + " Sales rose 28%.",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.render(text=text)
