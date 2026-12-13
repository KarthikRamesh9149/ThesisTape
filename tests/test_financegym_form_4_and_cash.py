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
