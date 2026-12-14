"""Protect exact issuer identities, financing amounts and Form 4 edition boundaries."""

import unittest
from dataclasses import replace
from decimal import Decimal

from evaluations.financegym_v2 import calculations, evidence, ownership
from evaluations.financegym_v2 import issuer_events as events
from tests.test_financegym_announcements import DAY, EXHIBIT, PARENT, ROW
from tests.test_financegym_v2_ownership import CIK, ORIGINAL, QUESTION, TICKET

CASH = "How much of Acorn's operating cash need could the equity offering cover?"
SALE = "What do the company's executives' stock sales disclosed this month imply?"


class OperatingCash(unittest.TestCase):
    def test_wrapped_filing_identity_and_cash_use_reach_checked_arithmetic(self):
        cover = PARENT.replace(
            b">Acorn Corp<",
            b'><b style="font-weight:bold;"><span>Acorn Corp</span></b><',
        )
        release = EXHIBIT.replace(
            b"</body>",
            b"<table><tr><td>&bull;</td><td>Net cash used in operating activities was $(28.3) million in the quarter.</td></tr></table></body>",
        )

        def load(parent, version=10):
            return events.excerpts(
                release, parent, ROW, DAY, "x.htm", CASH, version=version
            )

        prior = load(cover, 9)
        self.assertFalse(prior)
        self.assertTrue(events.relevant(CASH))
        current = load(cover)
        out = evidence.find_primary({}, current, CASH, DAY)
        cash = next(x for x in out.values() if "$(28.3)" in x.text)
        self.assertEqual(cash.available, ROW[3])
        self.assertFalse(evidence.find_primary({}, current, CASH, "2023-05-08"))
        cited = {
            "P1": cash.public(),
            "P2": {"text": "Gross proceeds were about $50 million."},
        }
        plan = calculations.Plan.model_validate(
            {
                "operations": [
                    {
                        "left": "P1:(28.3)",
                        "right": None,
                        "operator": "absolute",
                        "metric": "Cash use",
                        "unit": "million dollars",
                    },
                    {
                        "left": "P2:$50 million",
                        "right": "C1",
                        "operator": "subtract",
                        "metric": "Cash difference",
                        "unit": "million dollars",
                    },
                ]
            }
        )
        checked, errors = calculations.compile_plan(plan.operations, cited, None)
        self.assertFalse(errors)
        self.assertEqual(Decimal(checked["C2"]["value"]), Decimal("21.7"))
        self.assertEqual(checked["C2"]["evidence_ids"], ["P1", "P2"])
        for invalid in [
            cover.replace(b"Acorn Corp", b"Another Inc."),
            cover.replace(b"<span>", b"<a>").replace(b"</span>", b"</a>"),
            cover.replace(b"</span>", b"</strong>"),
            cover.replace(
                b"</body>",
                b'<ix:nonnumeric name="dei:EntityRegistrantName">Other Corp</ix:nonnumeric></body>',
            ),
        ]:
            self.assertFalse(load(invalid))


class FilingScope(unittest.TestCase):
    def test_post_transaction_amount_is_versioned_and_tied_to_one_row(self):
        raw = ORIGINAL.read_bytes()
        start, end = ownership.window(QUESTION, "2024-02-26")
        receipt = {
            "raw_url": TICKET.url(CIK, raw=True),
            "accession": TICKET.accession,
            "primary": TICKET.primary,
            "available": TICKET.available,
            "filed": TICKET.filed,
        }

        def parse(**kw):
            return ownership.replay_transactions(
                raw, {**receipt, **kw}, CIK, start, end
            )[0][-1]

        before = parse()
        after = parse(reader_version=2)
        self.assertNotIn("balance after", before.text)
        self.assertIn(
            "balance after this transaction for this security (direct): 166,288.7938 units",
            after.text,
        )
        self.assertEqual(after.locator, before.locator)
        self.assertEqual(after.edition, before.edition)
        with self.assertRaisesRegex(ValueError, "Unknown transaction reader"):
            parse(reader_version=True)
        self.assertTrue(ownership.TOPIC.search(SALE))
        self.assertTrue(
            ownership.TOPIC.search(
                "How far does the founder’s trading plan explain this sale?"
            )
        )
        self.assertFalse(
            ownership.TOPIC.search("Do same-store sales justify this valuation?")
        )

    def test_unique_owner_keeps_tranches_without_crossing_the_cutoff(self):
        from tests.test_financegym_v2_ownership import HINTS

        start, end = ownership.window(QUESTION, "2024-02-26")
        original = ownership.transactions(
            ORIGINAL.read_bytes(), TICKET, CIK, HINTS, start, end
        )[0][-1]
        self.assertIn("rohrbaugh", original.text.casefold())
        rows = [
            replace(
                original,
                locator="Table I, non-derivative transaction " + str(i),
                text=original.text[:180] + " Evidence." * 45,
            )
            for i in range(1, 6)
        ]
        later = replace(
            rows[0], available="2024-03-01", edition="https://example.org/future"
        )
        selected = evidence.find_primary(
            {"P1": rows[0]}, [*rows, later], QUESTION, "2024-02-26"
        )
        self.assertEqual(set(selected.values()), set(rows[1:]))
        self.assertFalse(
            ownership.named_trades(rows, "What were the company's reported sales?")
        )
        self.assertFalse(
            ownership.named_trades(
                [*rows, replace(rows[-1], edition="https://example.org/other")],
                QUESTION,
            )
        )
        joint = replace(
            original,
            text=original.text.replace(
                "Reporting owner:", "Reporting owners (joint filing):"
            ),
        )
        self.assertFalse(ownership.named_trades([joint], QUESTION))


class ExplicitTradeTests(unittest.TestCase):
    def test_dated_sale_and_option_exercise(self):
        for term in (
            "5 February 2024 option exercise",
            "February 5, 2024 stock sale",
            "5 February 2024 share purchases",
        ):
            phrase = f"Does Alex Perez’s {term} affect confidence?"
            self.assertTrue(ownership.TOPIC.search(phrase))
            self.assertEqual(ownership.dated_trades(phrase), {"2024-02-05"})
        self.assertFalse(ownership.dated_trades("31 February 2024 stock sale"))
        self.assertFalse(
            ownership.TOPIC.search("Were the 5 February 2024 retail sales weak?")
        )

    def test_one_named_person_and_one_named_day(self):
        q = "What did Alex Perez’s 5 February 2024 share sales signal?"
        row = evidence.Passage(
            "SEC 4",
            "https://example.org/1",
            "https://example.org/1",
            "SEC",
            "2024-02-07",
            ownership.KIND,
            "Table I",
            "Reporting owner: Perez Alex (director). 2024-02-05: 100 units of Class A sold.",
        )
        later = replace(
            row, text=row.text.replace("02-05", "02-06"), available="2024-02-08"
        )
        someone = replace(row, text=row.text.replace("Alex", "Tony"))
        self.assertEqual(ownership.named_trades([someone, later, row], q), [row])
        self.assertEqual(ownership.named_trades([row, later], q), [row])
        self.assertFalse(ownership.named_trades([someone, later], q))
        self.assertFalse(ownership.named_trades([someone, row], q.replace("Alex ", "")))
        self.assertFalse(
            ownership.named_trades(
                [row, replace(row, edition="https://example.org/2")], q
            )
        )
        self.assertFalse(
            ownership.named_trades(
                [row], q + " Compare with a 6 February 2024 stock sale."
            )
        )

    def test_only_eligible_filings_promoted_within_unchanged_cap(self):
        from datetime import date, timedelta
        from pathlib import Path
        from unittest.mock import patch

        q = "What do Jane Ford’s 1 February 2024 share sales mean?"
        seen = []

        def xml(url, **kwargs):
            seen.append(url)
            raise OSError()

        last = date(2024, 2, 20)
        rows = [
            ownership.Filing(
                f"0000001234-24-{i:06d}",
                "4",
                str(last),
                str(last),
                str(last - timedelta(days=i)),
                "trade.xml",
            )
            for i in range(20)
        ]
        with patch.object(ownership, "_ordered_filings", return_value=(rows, 20)):
            ownership.search("1234", [], q, str(last), None, xml, Path("."))
        self.assertEqual(len(seen), ownership.MAX_FILINGS)
        self.assertTrue(seen[0].endswith("000000123424000019/trade.xml"))
