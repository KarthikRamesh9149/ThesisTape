"""Operator tooling tests. The fictional source is never used to measure report performance."""

import csv
import tempfile
import unittest
from io import StringIO
from pathlib import Path

from evaluations.financegym_v2.evaluator.repair21 import reader


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.r = {
            "question": "How did sales change? <test>",
            "cutoff": "2024-05-09",
            "criteria": {"pre": ["sales", "margin", "reason", "risk"], "post": []},
            "report": "Sales revenue rose [P1].\nhttps://example.invalid",
            "support": {
                "P1": {
                    "available": "2024-05-09",
                    "url": "https://example.invalid",
                    "text": "Revenue rose this year.",
                    "locator": "page one",
                }
            },
        }
        self.rows = {
            "a" * 32: self.r,
            "b" * 32: {**self.r, "report": "", "support": {}},
        }
        book = reader.materials(self.rows)
        self.sheet = list(csv.reader(StringIO(book["scores.csv"].decode())))
        for line in self.sheet[1:]:
            line[3:] = [
                "1",
                "Sales revenue rose",
                "P1",
                "Revenue rose",
                "Example of a bound quote.",
                "no",
            ]

    def check(self):
        out = StringIO()
        csv.writer(out).writerows(self.sheet)
        return reader.validate(self.rows, out.getvalue())

    def test_missing_slot_in_denominator_and_wrong_claim_rejected(self):
        result = self.check()
        self.assertEqual(result["b" * 32]["zeros"], 10)
        self.assertEqual(result["a" * 32]["forecast"], 4)
        for col, bad in [
            (1, "F2"),
            (3, "5"),
            (4, "https://example.invalid"),
            (5, "P2"),
            (6, "Revenue fell"),
            (7, ""),
            (8, "yes"),
        ]:
            with self.subTest(col=col):
                old = self.sheet[1][col]
                self.sheet[1][col] = bad
                with self.assertRaises(ValueError):
                    self.check()
                self.sheet[1][col] = old
        self.sheet.pop()
        with self.assertRaises(ValueError):
            self.check()

    def test_repeated_header_extra_column_or_blank_marks(self):
        self.sheet[0].append("source_quote")
        with self.assertRaises(ValueError):
            self.check()
        self.sheet[0].pop()
        self.sheet[-1].pop()
        with self.assertRaises(ValueError):
            self.check()
        with self.assertRaises(ValueError):
            reader.validate(
                self.rows, reader.materials(self.rows)["scores.csv"].decode()
            )

    def test_dates_assignments_escape_and_masking(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "reading"
            reader.prepare(self.rows, p)
            reader.verify(p, self.rows)
            book = p / "for-reader" / "book.html"
            self.assertIn("&lt;test&gt;", book.read_text())
            self.assertNotIn("a" * 32, book.read_text())
            book.write_bytes(b"replacement")
            with self.assertRaises(ValueError):
                reader.verify(p, self.rows)
        self.r["support"]["P1"]["available"] = "2024-05-10"
        with self.assertRaises(ValueError):
            reader.materials(self.rows)
        self.r["support"]["P1"]["available"] = "2024-05-08"
        self.r["question"] = "adaptive route"
        with self.assertRaises(ValueError):
            reader.materials(self.rows)
