"""Release-table retrieval, source provenance, and point-in-time boundaries."""

import json
import unittest
from dataclasses import replace
from zipfile import ZipFile

from evaluations.financegym_v2 import evidence, workflow
from evaluations.financegym_v2 import release_tables as tables
from scripts.research_desk_agent import Ref

LAYOUT = """
GDP release tables
Table 1. Real GDP levels
Table 2. Contributions to growth

Table 1. Real GDP levels
Millions of dollars          2022  2023
Transportation                100   112
Construction                   30    35
Table 2. Contributions to growth
                              2022  2023
                              Q4    Q1
Percent change at annual rate:
1 Gross domestic product       1.2   2.3   1
Percentage points at annual rates:
2 Transportation              -0.4   0.8   2
3 Construction                 0.6   0.3   3
"""


class ReleaseTableTests(unittest.TestCase):
    def setUp(self):
        url = "https://publisher.example/release.pdf"
        self.table = evidence.Passage(
            "Quarterly release",
            url + "#page=4",
            url,
            "Statistical office",
            "2023-05-01",
            tables.TABLE_KIND,
            "p. 4",
            next(tables.table_sections(LAYOUT)),
        )
        self.question = (
            "How did transportation and construction contribute to GDP growth in 2023?"
        )
        self.cutoff = evidence.day(self.table.available)

    def focused(self, candidates, chars=3600):
        return tables.contribution_rows(
            candidates,
            [self.table.edition],
            self.question,
            self.cutoff,
            chars,
        )

    def test_contents_levels_and_other_unit_sections_are_excluded(self):
        self.assertEqual(len(list(tables.table_sections(LAYOUT))), 1)
        [packet] = self.focused([self.table, self.table])
        self.assertEqual((packet.url, packet.locator), (self.table.url, "p. 4"))
        text = evidence.clean(packet.text)
        self.assertIn("2022 2023 Q4 Q1 Percentage points at annual rates:", text)
        self.assertIn("Transportation -0.4 0.8 2", text)
        self.assertIn("Construction 0.6 0.3 3", text)
        self.assertNotIn("1.2 2.3", text)
        self.assertNotIn("Millions of dollars", text)
        self.assertFalse(
            evidence.select([self.table], [self.question], self.table.available)
        )
        self.assertEqual(self.focused([self.table], chars=30), [])
        self.assertEqual(
            sum(len(p.text) for p in self.focused([self.table], len(packet.text))),
            len(packet.text),
        )

    def test_ineligible_date_edition_and_scheme(self):
        self.assertEqual(
            self.focused(
                [
                    replace(self.table, available="2023-05-02"),
                    replace(
                        self.table, edition="https://unrelated.example/release.pdf"
                    ),
                    replace(
                        self.table, url="http://publisher.example/release.pdf#page=4"
                    ),
                ]
            ),
            [],
        )
        self.assertEqual(
            tables.contribution_rows(
                [self.table],
                [self.table.edition],
                "What drove construction in 1999?",
                self.cutoff,
                1000,
            ),
            [],
        )

    def cached_edition(self, identifier):
        row = next(r for r in evidence.editions() if r["id"] == identifier)
        path = evidence.CACHE / (row["sha256"] + ".pdf")
        if not path.is_file():
            self.skipTest(
                "The hash-pinned publisher PDF is absent from the local edition cache"
            )
        return row, evidence.pdf_passages(row, path.read_bytes())

    def test_exports_on_different_page_of_bundled_2020_release(self):
        # This public-source archive also exercises the normal PDF path in a clean checkout.
        root = evidence.ROOT.parent / "paired"
        source = next(
            case["sources"][0]
            for case in json.loads((root / "development.json").read_bytes())
            if case["case_id"] == "bea-20q4-advance"
        )
        with ZipFile(root / "development-sources.zip") as archive:
            raw = archive.read(f"objects/{source['sha256']}.pdf")
        row = {
            **source,
            "id": "advance",
            "date": source["published"],
            "available": source["published"],
            "publisher": "BEA",
            "zone": "America/New_York",
        }
        corpus = evidence.pdf_passages(row, raw)
        lead = next(p for p in corpus if p.locator == "p. 1")
        picked = evidence.find_primary(
            {"P1": lead},
            corpus,
            "What did exports contribute to GDP growth in the fourth quarter of 2020?",
            source["published"],
            chars=1000,
        )
        [table] = [
            p for p in picked.values() if "Percentage points at annual rates:" in p.text
        ]
        self.assertEqual(table.url, source["url"] + "#page=10")
        self.assertRegex(
            evidence.clean(table.text), r"44 Exports [^A-Za-z]+ 4\.89 2\.01 44\b"
        )

    def test_bea_advance_release_through_normal_page_lookup(self):
        row, corpus = self.cached_edition("bea-q3-advance")
        question = "What did consumer spending and inventories contribute to real GDP growth in the third quarter of 2023?"
        contents = next(
            p for p in corpus if p.locator == "p. 6" and "Table 2." in p.text
        )
        picked = evidence.find_primary(
            {"P1": contents}, corpus, question, row["available"], chars=1200
        )
        packet = next(
            p for p in picked.values() if "Percentage points at annual rates:" in p.text
        )
        text = evidence.clean(packet.text)
        self.assertEqual(packet.url, row["url"] + "#page=8")
        self.assertIn("Table 2. Contributions to Percent Change", text)
        self.assertIn("2022 2023 Line Q4 Q1", text)
        self.assertRegex(
            text, r"2 Personal consumption expenditures [^A-Za-z]+ 0\.55 2\.69 2\b"
        )
        self.assertRegex(
            text, r"40 Change in private inventories [^A-Za-z]+ 0\.00 1\.32 40\b"
        )
        quotes = [
            Ref(passage="P1", quote=evidence.clean(line))
            for line in packet.text.splitlines()
            if "Personal consumption" in line or "private inventories" in line
        ]
        task = workflow.Task(question, row["available"])
        claim = workflow.Claim(
            mode="fact",
            text="Consumer spending contributed {{P1|2.69}} percentage points and inventories contributed {{P1|1.32}} percentage points.",
            citations=quotes,
        )
        sources = {"P1": packet.public()}
        compiled = workflow.compile_claim(claim, task, sources, {})
        self.assertIn(
            "inventories contributed 1.32 percentage points", compiled["text"]
        )
        wrong = claim.model_copy(
            update={"text": claim.text.replace("percentage points", "percent")}
        )
        with self.assertRaisesRegex(ValueError, "unit"):
            workflow.compile_claim(wrong, task, sources, {})
        self.assertLessEqual(sum(len(p.text) for p in picked.values()), 1200)
        self.assertFalse(
            evidence.find_primary({"P1": contents}, corpus, question, "2023-10-25")
        )
        self.assertTrue(
            all(
                p.kind != tables.TABLE_KIND
                for p in evidence.select(corpus, [question], row["available"]).values()
            )
        )

    def test_canadian_table_with_multiple_measures_and_adjacent_levels_table(self):
        row, corpus = self.cached_edition("ca-gdp")
        headline = next(p for p in corpus if p.locator == "p. 1")
        question = "How did household spending and inventories contribute to Canadian real GDP growth in the first quarter of 2025?"
        picked = evidence.find_primary(
            {"P1": headline}, corpus, question, row["available"], chars=1800
        )
        packet = next(p for p in picked.values() if p.text.startswith("Table 4\n"))
        text = evidence.clean(packet.text)
        self.assertEqual(packet.url, row["url"] + "#page=12")
        self.assertIn("millions of chained (2017) dollars percentage points", text)
        self.assertIn("Fourth quarter 2024 First quarter 2025", text)
        self.assertIn("implicit price indexes", text)
        self.assertIn(
            "Household final consumption expenditure 1,393,874 1,398,043 0.162 0.393 0.654",
            text,
        )
        self.assertIn("Investment in inventories -6,002 2,698 0.344 -0.093 1.387", text)
        self.assertNotIn("Table 3", text)
