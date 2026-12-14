"""Mixed earnings and acquisition evidence, and link-preserving recovery."""

import unittest

from evaluations.financegym_v2 import batch_recovery as recovery
from evaluations.financegym_v2 import evidence
from evaluations.financegym_v2 import issuer_events as events
from tests.test_financegym_announcements import DAY, EXHIBIT, PARENT, ROW

QUESTION = "At Acorn's first quarter 2023 results, what did the acquisition and same-restaurant sales contribute to sales? Compare the two brands."
BODY = (
    EXHIBIT.split(b"<table>")[0]
    + b"""
<div>First Quarter 2023 Financial Highlights</div>
<div>Total sales increased 8% to $3 billion, driven by same-restaurant sales and acquired units.</div>
<div>Same-restaurant sales:</div>
<table><tr><td>Consolidated*</td><td>3.1%</td></tr><tr><td>Brand Red</td><td>4.5%</td></tr>
<tr><td>Brand Gold</td><td>1.4%</td></tr></table>
<p>* Will not include the acquired units until they have been operated for 12 months.</p>
<p>Expected expense synergies of $180 million from consolidated operations.</p>
</body></html></TEXT></DOCUMENT>"""
)


class RecoverySourceTests(unittest.TestCase):
    def test_compacted_links_preserve_the_reviewed_claim_and_full_destination(self):
        line = "**Base case.** Demand could rise. [P2, table 4](<https://example.org/q#row>)"
        tiny = "**Base case.** Demand could rise. [P2, table 4][source-P2]"
        refs = tiny + "\n\n[source-P2]: <https://example.org/q#row>\n"
        self.assertEqual(recovery.full_links(tiny, refs), line)
        self.assertEqual(recovery.full_links(line, line), line)
        for edit in ("q#next", "z#row"):
            self.assertNotEqual(
                recovery.full_links(tiny, refs.replace("q#row", edit)), line
            )
        with self.assertRaises(ValueError):
            recovery.full_links(tiny.replace("source-P2", "source-P1"), refs)
        with self.assertRaises(ValueError):
            recovery.full_links(tiny, refs + "[source-P2]: <https://example.org/x>\n")

    def test_mixed_results_keep_total_and_group_rates_with_scope(self):
        result = events.excerpts(BODY, PARENT, ROW, DAY, "x.htm", QUESTION)
        texts = [p.text for p in result]
        self.assertTrue(
            any(
                "Consolidated* 3.1%" in s
                and "Brand Gold 1.4%" in s
                and "Same-restaurant sales:" in s
                for s in texts
            )
        )
        self.assertTrue(any("Total sales increased 8%" in s for s in texts))
        self.assertTrue(any("Will not include the acquired units" in s for s in texts))
        self.assertTrue(any("expense synergies" in s for s in texts))
        late = evidence.find_primary({}, result, QUESTION, "2023-05-08")
        self.assertFalse(late)
        extra = evidence.find_primary({}, result, QUESTION, DAY)
        for token in (
            "Total sales increased 8%",
            "Brand Gold 1.4%",
            "Will not include the acquired units",
        ):
            self.assertTrue(any(token in entry.text for entry in extra.values()))
        legacy = events.excerpts(BODY, PARENT, ROW, DAY, "x.htm", QUESTION, version=5)
        self.assertFalse(any("Brand Gold 1.4%" in p.text for p in legacy))

    def test_no_inferred_basis_for_another_table(self):
        for body in (
            BODY.replace(b"Same-restaurant sales:", b"Total store count:"),
            BODY.replace(
                b"Same-restaurant sales:",
                b"Same-restaurant sales:</div><div>Unrelated rates",
            ),
            BODY.replace(b"First Quarter 2023 Financial Highlights", b"Other metrics"),
        ):
            self.assertFalse(
                any(
                    "Brand Gold 1.4%" in p.text
                    for p in events.excerpts(body, PARENT, ROW, DAY, "x.htm", QUESTION)
                )
            )
