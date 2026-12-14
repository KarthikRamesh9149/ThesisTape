"""A reference quarter is not a publication date. Never use a later vintage."""

import tempfile
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from evaluations.financegym_v2 import stats_nz as nz
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import find_primary
from evaluations.financegym_v2.gateway import PublicGateway
from evaluations.financegym_v2.web_session import restore_passages
from scripts.disney_hulu_case import CaseError


def workbook(series, changes=None, modified="2024-07-17T06:00:00Z"):
    cpi = series == nz.CPI
    tables = {
        "Contents": {
            "A1": series.replace("-", " ") + ": June 2024 quarter",
            "A37": "Published by Stats NZ",
            "A38": "18 July 2024",
            "A39": "www.stats.govt.nz",
        }
    }
    if cpi:
        tables["1"] = {
            "A1": "Table 1",
            "A3": "Consumers price index",
            "O7": "All groups",
            "Q8": "Percentage change",
            "Q9": "From previous quarter",
            "S9": "From same quarter of previous year",
            "A44": "2024",
            "B45": "Jun",
            "Q45": 0.4,
            "S45": 3.3,
        }
    else:
        for n, title, series_id, value in [
            (3, "retail sales values", "SF91CS", 1.5),
            (
                4,
                "sales volumes (expressed in September 2010 quarter prices)",
                "SF91KS",
                -0.2,
            ),
        ]:
            tables[f"Table {n}"] = {
                "A1": f"Table {n}",
                "A3": f"Seasonally adjusted {title}(1)(2)",
                "S6": "2024",
                "U7": "Jun",
                "D26": series_id,
                "A28": "Percentage change from previous quarter(3)",
                "A46": "All industries total",
                "U46": value,
            }
    for sheet, updates in (changes or {}).items():
        tables[sheet].update(updates)
    stream = BytesIO()
    with ZipFile(stream, "w") as z:
        z.writestr("docProps/core.xml", f"<core><modified>{modified}</modified></core>")
        texts = []
        sheets = []
        links = []
        for idx, (title, cells) in enumerate(tables.items(), 1):
            sheets.append(f'<sheet name="{title}" r:id="rId{idx}"/>')
            links.append(
                f'<Relationship Id="rId{idx}" Target="worksheets/sheet{idx}.xml"/>'
            )
            entries = []
            for key, value in cells.items():
                kind = "n"
                if isinstance(value, str):
                    texts.append("<si><t>" + value + "</t></si>")
                    value = len(texts) - 1
                    kind = "s"
                entries.append(f'<c r="{key}" t="{kind}"><v>{value}</v></c>')
            z.writestr(
                f"xl/worksheets/sheet{idx}.xml",
                "<worksheet>" + "".join(entries) + "</worksheet>",
            )
        z.writestr("xl/sharedStrings.xml", "<sst>" + "".join(texts) + "</sst>")
        z.writestr(
            "xl/workbook.xml",
            '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            + "".join(sheets)
            + "</workbook>",
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            "<Relationships>" + "".join(links) + "</Relationships>",
        )
    return stream.getvalue()


class StatsNZTests(unittest.TestCase):
    question = "Compare consumer demand and inflation in New Zealand."
    end = date(2024, 7, 18)
    period = date(2024, 6, 30)

    def check(self, series, **changes):
        return nz.extract(
            workbook(series, **changes),
            series,
            self.period,
            nz.urls(series, self.period)[0],
            self.end,
        )

    def test_basis_period_and_absolute_edition(self):
        inflation = self.check(nz.CPI)
        self.assertIn("3.3%", inflation.text)
        self.assertIn("same quarter of previous year", inflation.text)
        retail = self.check(nz.RETAIL)
        self.assertIn("-0.2%", retail.text)
        self.assertIn("1.5%", retail.text)
        self.assertIn("previous quarter", retail.text)
        self.assertEqual(retail.available, self.end.isoformat())
        self.assertEqual(nz.series("How did Australian household demand change?"), [])
        self.assertEqual(nz.series("New Zealand GDP growth"), [])

    def test_reject_future_vintage_wrong_scope_and_altered_tables(self):
        for series, changes in [
            (nz.RETAIL, {"Contents": {"A38": "19 July 2024"}}),
            (
                nz.RETAIL,
                {"Contents": {"A1": "Retail trade survey: March 2024 quarter"}},
            ),
            (nz.RETAIL, {"Table 4": {"U7": "Mar"}}),
            (nz.RETAIL, {"Table 4": {"A46": "Core retail"}}),
            (nz.RETAIL, {"Table 4": {"U46": "4"}}),
            (nz.CPI, {"1": {"S9": "From previous quarter"}}),
            (nz.CPI, {"1": {"O7": "Transport"}}),
            (nz.CPI, {"1": {"A44": "2023"}}),
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.check(series, changes=changes)
        with self.assertRaises(ValueError):
            self.check(nz.RETAIL, modified="2024-07-18T20:23:00Z")
        with self.assertRaises(ValueError):
            nz.extract(
                workbook(nz.CPI),
                nz.CPI,
                self.period,
                "https://example.org/wrong.xlsx",
                self.end,
            )

    def test_public_route_sync_restore_and_tamper(self):
        def fetch(url, *, max_bytes):
            if "/June-" not in url and "-June-" not in url:
                raise OSError("No older edition in fixture")
            return workbook(nz.RETAIL if "Retail-trade" in url else nz.CPI)

        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            day = self.end.isoformat()
            task = w.Task(self.question, day)
            route = PublicGateway(task, folder, folder, http=fetch)
            route.library = []
            job = w.core.Search(query=self.question, titles=[], filing_terms="")
            route._archive_search = lambda *_: {
                "request": {"max_date": day},
                "sources": [],
                "service_failures": {},
            }
            route._publisher_record = lambda *_: {
                "entries": [],
                "lookups": {},
                "failures": {},
            }
            route._quarterly_filing = lambda *_: []
            got = route([job], day)
            self.assertEqual(len(got), 2)
            self.assertEqual(
                set(find_primary({}, got, self.question, day).values()), set(got)
            )
            proof = {
                "passages": [p.public() for p in got],
                "search_health": route.health,
            }
            self.assertEqual(restore_passages(proof, day, folder, self.question), got)
            with self.assertRaises(CaseError):
                restore_passages(proof, "2024-07-17", folder, self.question)
            with self.assertRaises(CaseError):
                restore_passages(
                    {**proof, "search_health": []}, day, folder, self.question
                )
            proof["passages"][0]["text"] += " 99%."
            with self.assertRaises(CaseError):
                restore_passages(proof, day, folder, self.question)
            proof["passages"] = [p.public() for p in got]
            next(folder.glob("*.xlsx")).write_bytes(b"changed")
            with self.assertRaises(CaseError):
                restore_passages(proof, day, folder, self.question)

    def test_cutoff_hides_unpublished_series_and_its_identity(self):
        with tempfile.TemporaryDirectory() as d:

            def fetch(url, *, max_bytes):
                return workbook(nz.RETAIL if "Retail-trade" in url else nz.CPI)

            rows, health = nz.search(self.question, "2024-07-17", Path(d), fetch)
            self.assertEqual(rows, [])
            self.assertEqual(health, {"source": nz.KIND, "editions": []})
            self.assertFalse(list(Path(d).iterdir()))

    def test_unavailable_publisher_stops_further_requests(self):
        attempted = []

        def unavailable(url, *, max_bytes):
            attempted.append(url)
            raise TimeoutError

        with tempfile.TemporaryDirectory() as d:
            rows, health = nz.search(self.question, "2024-07-18", Path(d), unavailable)
        self.assertFalse(rows)
        self.assertEqual(len(attempted), 1)
        self.assertEqual(health["unavailable"], "transport")
