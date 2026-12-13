import gzip
import json
import re
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from evaluations.financegym_v2 import ownership, workflow
from evaluations.financegym_v2.evaluator import ownership_replay
from evaluations.financegym_v2.evaluator import ownership_study as study
from evaluations.financegym_v2.evidence import digest, find_primary, select
from evaluations.financegym_v2.gateway import PublicGateway
from evaluations.financegym_v2.web_session import WebSession, restore_passages
from evaluations.financegym_v2.workflow import Task
from scripts.research_desk_agent import Search

ORIGINAL = (
    Path(ownership.__file__).parent
    / "evaluator/ownership_witness/0001225208-24-002773.xml"
)
CIK = "19617"
HINTS = ["JPMorgan Chase"]
CUTOFF = "2024-02-26"
TICKET = ownership.Filing(
    "0001225208-24-002773",
    "4",
    "2024-02-22",
    "2024-02-22",
    "2024-02-22",
    "xslF345X05/doc4.xml",
)
QUESTION = (
    "What insider sales did Troy Rohrbaugh report at JPMorgan Chase in February 2024?"
)


def directory(*filings):
    keys = (
        "accessionNumber",
        "form",
        "filingDate",
        "acceptanceDateTime",
        "reportDate",
        "primaryDocument",
    )
    return {k: [row[i] for row in filings] for i, k in enumerate(keys)}


def row(f=TICKET, accepted="2024-02-22T23:51:41Z"):
    return f.accession, f.form, f.filed, accepted, f.period, f.primary


class OwnershipEvidence(unittest.TestCase):
    def setUp(self):
        self.raw = ORIGINAL.read_bytes()
        self.assertEqual(
            digest(self.raw),
            "bc1f02bb60a42f9bf172a2d2a189619b034f870ec8ea5006bb7496f999fd002d",
        )
        self.start, self.end = ownership.window(QUESTION, CUTOFF)
        self.registry = {
            "0": {"cik_str": 19617, "ticker": "JPM", "title": "JPMorgan Chase & Co."}
        }

    def extract(self, raw, hint=HINTS, f=TICKET):
        return [
            r[-1]
            for r in ownership.transactions(raw, f, CIK, hint, self.start, self.end)
        ]

    def test_original_exact_price_reporter_scope_and_no_holding(self):
        (p,) = self.extract(self.raw)
        self.assertEqual(p.url, TICKET.url(CIK))
        self.assertEqual(p.available, "2024-02-22")
        self.assertEqual(p.locator, "Table I, non-derivative transaction 1")
        for s in (
            "Rohrbaugh Troy L",
            "75,000 units of Common Stock disposed",
            "182.7354",
            "Ownership: direct.",
            "Code S",
            "10b5-1",
        ):
            self.assertIn(s, p.text)
        self.assertNotIn("89.3882", p.text)
        self.assertEqual(self.extract(self.raw, ["another issuer"]), [])
        self.assertEqual(
            self.extract(self.raw, f=replace(TICKET, period="2024-02-21")), []
        )

    def test_portable_evidence_covers_registered_cases_and_omits_external_search_content(
        self,
    ):
        packet = json.loads(gzip.decompress(ownership_replay.PACKET.read_bytes()))
        cases = [
            case
            for path in ownership_replay.REGISTERS
            for case in json.loads(path.read_bytes())
        ]
        self.assertEqual({c["ticker"] for c in cases}, set(packet["cases"]))
        for path in ownership_replay.REGISTERS:
            self.assertEqual(packet["registers"][path.name], digest(path.read_bytes()))
        for case in cases:
            item = packet["cases"][case["ticker"]]
            originals = {r["raw_url"] for r in item["sources"]}
            for p in item["selected"]:
                self.assertEqual(p["kind"], "sec_ownership")
                self.assertLessEqual(p["available"], case["cutoff"])
                self.assertIn(re.sub(r"/xslF345X\d{2}/", "/", p["url"]), originals)

    def test_portable_verifier_rejects_a_changed_original_without_contacting_sec(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(
                ownership_replay,
                "publisher_bytes",
                side_effect=AssertionError("unexpected download"),
            ),
        ):
            path = Path(temp) / "source.xml"
            path.write_bytes(self.raw)
            ownership_replay.ensure_file(
                path, TICKET.url(CIK), digest(self.raw), "application/xml", fetch=False
            )
            path.write_bytes(self.raw + b" ")
            with self.assertRaisesRegex(ValueError, "Changed local SEC source"):
                ownership_replay.ensure_file(
                    path,
                    TICKET.url(CIK),
                    digest(self.raw),
                    "application/xml",
                    fetch=False,
                )

    def test_future_trades_other_issuer_and_ambiguous_registry(self):
        data = self.raw.replace(
            b"<value>2024-02-22</value>", b"<value>2024-02-23</value>"
        )
        self.assertEqual(self.extract(data), [])
        self.assertEqual(
            self.extract(
                self.raw.replace(b"<issuerCik>0000019617", b"<issuerCik>0000019618")
            ),
            [],
        )
        self.assertEqual(
            ownership.issuers(self.registry, [], "JPMorgan (NYSE: JPM)"),
            [(CIK, ["JPM"])],
        )
        self.assertEqual(
            ownership.issuers(
                self.registry, [], "insider transactions (JPM recommended by analysts)"
            ),
            [],
        )
        dup = {
            **self.registry,
            "1": {"cik_str": 19618, "ticker": "ZZZ", "title": "JPMorgan Chase Corp"},
        }
        self.assertEqual(ownership.issuers(dup, HINTS, QUESTION), [])
        self.assertEqual(ownership.issuers(self.registry, [], QUESTION), [(CIK, HINTS)])

    def test_officer_disposition_and_footnote_reach_the_writer_before_extra_awards(
        self,
    ):
        base = self.extract(self.raw)[0]
        awards = [
            replace(
                base,
                title=f"Grant {n}",
                text="A director received an award. Code A (award).",
            )
            for n in range(8)
        ]
        disposed = replace(
            base,
            title="Issuer insider transactions, Officer (Chief Financial Officer)",
            text="Reporting owner: Officer (Chief Financial Officer). Disposed. Code D (disposition to the issuer). Shares forfeited.",
        )
        sale = replace(
            base,
            title="Issuer insider transactions, President and CEO",
            text="Reporting owner: CEO. Disposed. Code S (open-market or private sale).",
        )
        later = replace(
            disposed, available="2024-03-16", text="Later related transaction."
        )
        question = "What do reported insider sales by the CEO and CFO mean?"
        result = list(
            find_primary(
                {}, [*awards, later, disposed, sale], question, CUTOFF
            ).values()
        )
        self.assertIn(disposed, result)
        self.assertIn(sale, result)
        self.assertNotIn(later, result)
        self.assertLessEqual(len(result), 3)
        self.assertNotIn(
            disposed,
            find_primary(
                {"P1": disposed}, [*awards, disposed, sale], question, CUTOFF
            ).values(),
        )
        self.assertEqual(
            list(
                find_primary({}, [*awards, disposed, sale], QUESTION, CUTOFF).values()
            ),
            awards[:3],
        )

    def test_normal_claim_compiler_binds_both_numbers_to_the_filed_row(self):
        (p,) = self.extract(self.raw)
        quote = p.text.partition(" Ownership:")[0]

        def compile_amounts(qty, price):
            statement = (
                "Rohrbaugh disclosed a sale of {{P1|"
                + qty
                + "}} units of common stock "
                "at a reported price of {{P1|" + price + "}} per unit."
            )
            claim = workflow.Claim(
                mode="fact",
                text=statement,
                citations=[workflow.core.Ref(passage="P1", quote=quote)],
            )
            return workflow.compile_claim(
                claim, Task(QUESTION, CUTOFF), {"P1": p.public()}, {}
            )

        self.assertIn("182.7354", compile_amounts("75,000", "182.7354")["text"])
        for qty, price in (("75,001", "182.7354"), ("75,000", "182.7355")):
            with (
                self.subTest(qty=qty, price=price),
                self.assertRaisesRegex(ValueError, "outside the quoted witness"),
            ):
                compile_amounts(qty, price)

    def test_time_window_and_not_yet_public_filing(self):
        self.assertEqual(
            ownership.window("during December 2023", "2024-01-04"),
            (date(2023, 12, 1), date(2023, 12, 31)),
        )
        self.assertEqual(
            ownership.window("in Q1 2024", CUTOFF),
            (date(2024, 1, 1), date(2024, 2, 26)),
        )
        for accepted in (
            "2024-02-27T00:01:00Z",
            "2024-02-26T19:01:00-05:00",
            "2024-02-26T19:01:00",
        ):
            with self.subTest(accepted=accepted):
                payload = {
                    "cik": CIK,
                    "filings": {"recent": directory(row(accepted=accepted))},
                }
                self.assertEqual(
                    ownership.filings(
                        Mock(return_value=json.dumps(payload)),
                        CIK,
                        self.start,
                        self.end,
                        CUTOFF,
                    ),
                    [],
                )

    def test_share_count_does_not_prove_a_sale_or_another_officers_action(self):
        def issued(role, code):
            root = ET.fromstring(self.raw)
            root.find(".//officerTitle").text = role
            root.find(".//transactionCode").text = code
            return self.extract(ET.tostring(root))[0].public()

        docs = {
            "P1": issued("Chief Financial Officer", "D"),
            "P2": issued("President and CEO", "S"),
            "P3": issued("Chief Financial Officer", "S"),
        }

        def compile_action(text, refs=("P1",), mode="fact"):
            claim = workflow.Claim(
                mode=mode,
                text=text,
                citations=[
                    workflow.core.Ref(passage=k, quote=docs[k]["text"][:202])
                    for k in refs
                ],
            )
            return workflow.compile_claim(
                claim,
                Task("What do the CEO and CFO insider sales imply?", CUTOFF),
                docs,
                {},
            )

        for text, refs in (
            ("The CFO sold {{P1|75,000}} units.", ("P1",)),
            ("The CFO disclosed a sale of {{P1|75,000}} shares.", ("P1", "P2")),
            ("Both the CEO and CFO sold shares.", ("P1", "P2")),
            ("The CFO sold {{P2|75,000}} shares.", ("P2",)),
            ("The CEO bought {{P2|75,000}} shares.", ("P2",)),
            ("The CEO sold {{P2|182.7354}} shares.", ("P2",)),
            (
                "The CFO sold {{P1|75,000}} shares and the CEO sold {{P2|75,000}} shares.",
                ("P1", "P2"),
            ),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "Form 4"):
                compile_action(text, refs)
        for text, refs in (
            ("The CEO sold {{P2|75,000}} shares.", ("P2",)),
            (
                "The CEO sold {{P2|75,000}} shares and the CFO sold {{P3|75,000}} shares.",
                ("P2", "P3"),
            ),
            (
                "The CFO had no reported sale while the CEO sold {{P2|75,000}} shares.",
                ("P1", "P2"),
            ),
            (
                "The CFO reported a disposition to the issuer, not a market sale.",
                ("P1",),
            ),
            (
                "The CEO sold {{P2|75,000}} shares while the CFO reported a disposition to the issuer.",
                ("P2", "P1"),
            ),
            ("The CFO made no reported sale in this row.", ("P1",)),
        ):
            with self.subTest(text=text):
                self.assertTrue(compile_action(text, refs))
        self.assertTrue(
            compile_action(
                "If the CFO sold shares later, the signal could change.",
                mode="conditional",
            )
        )

    def test_allowed_shards_amendments_and_conflicting_metadata(self):
        shard = "CIK0000019617-submissions-001.json"
        amended = replace(
            TICKET,
            accession="0001225208-24-009999",
            form="4/A",
            filed="2024-02-23",
            available="2024-02-23",
        )
        later = replace(amended, accession="0001225208-24-000001", filed="2024-02-27")

        def lookup(rows, other):
            a = {"name": shard, "filingFrom": "2024-02-01", "filingTo": "2024-02-23"}
            index = {
                "cik": CIK,
                "filings": {
                    "recent": rows,
                    "files": [
                        a,
                        {**a, "name": "../future.json"},
                        {
                            **a,
                            "name": "CIK0000019617-submissions-345.json",
                            "filingFrom": "2025-01-01",
                        },
                    ],
                },
            }

            def get(url, **kwargs):
                if url.endswith("/" + shard):
                    return json.dumps(other)
                self.assertEqual(url, ownership.SUBMISSIONS + "CIK0000019617.json")
                return json.dumps(index)

            return ownership.filings(get, CIK, self.start, self.end, CUTOFF)

        self.assertEqual(
            lookup(
                directory(row(amended, "2024-02-23T20:19:02Z"), row(later)),
                directory(row()),
            ),
            [amended],
        )
        self.assertEqual(lookup(directory(row(later)), directory(row())), [TICKET])
        self.assertFalse(
            lookup(
                directory(row(replace(amended, primary="../secret.xml"))),
                directory(row()),
            )
        )
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            lookup(directory(row()), directory(row(replace(TICKET, primary="lie.xml"))))

    def test_wrong_issuer_index_returns_no_candidates_and_opens_no_filing(self):
        http = Mock(return_value=json.dumps({"cik": "999999"}))
        self.assertEqual(ownership.filings(http, CIK, self.start, self.end, CUTOFF), [])
        xml = Mock(side_effect=AssertionError("Unexpected XML fetch"))
        rows, receipt = ownership.search(CIK, HINTS, QUESTION, CUTOFF, http, xml, None)
        self.assertEqual(rows, [])
        self.assertEqual(receipt["filings_examined"], 0)
        xml.assert_not_called()

    def test_clustered_grants_do_not_exhaust_a_multi_month_search(self):
        def item(number, stamp):
            filing = replace(
                TICKET,
                accession=f"0001225208-24-{number:06d}",
                filed=stamp,
                available=stamp,
                period=stamp,
            )
            return row(filing, stamp + "T13:00:00Z")

        entries = [item(i, "2024-02-22") for i in range(14)]
        entries += [item(20, "2024-01-09"), item(21, "2024-02-27")]

        def select(items, start):
            metadata = {"cik": CIK, "filings": {"recent": directory(*items)}}
            return ownership.filings(
                Mock(return_value=json.dumps(metadata)), CIK, start, self.end, CUTOFF
            )

        picked = select(entries, date(2024, 1, 1))
        self.assertEqual(len(picked), 12)
        self.assertEqual({v.period for v in picked}, {"2024-01-09", "2024-02-22"})
        self.assertEqual(picked, select(reversed(entries), date(2024, 1, 1)))
        self.assertEqual(
            [v.accession for v in select(entries, self.start)],
            [v[0] for v in reversed(entries[2:14])],
        )

    def test_reextract_original_before_accepting_an_ownership_passage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            raw_index = {"cik": CIK, "filings": {"recent": directory(row())}}
            rows, health = ownership.search(
                CIK,
                HINTS,
                QUESTION,
                CUTOFF,
                Mock(return_value=json.dumps(raw_index)),
                Mock(return_value=self.raw),
                path,
            )
            (p,) = rows

            def restore(items, source=health, question=QUESTION):
                return restore_passages(
                    {
                        "passages": [v.public() for v in items],
                        "search_health": [source],
                    },
                    CUTOFF,
                    path,
                    question,
                )

            self.assertEqual(restore(rows), rows)
            for damaged in (
                replace(p, text=p.text.replace("75,000", "750,000")),
                replace(p, text=p.text.replace("Code S", "Code F")),
                replace(p, text=p.text.replace("182.7354", "182.7355")),
                replace(p, text=p.text.replace("Rohrbaugh", "CEO")),
                replace(p, publisher="Another bank"),
                replace(p, title=p.title + " (amended)"),
                replace(p, locator=p.locator[:-1] + "2"),
            ):
                with self.subTest(field=damaged.locator), self.assertRaises(ValueError):
                    restore([damaged])
            for bad in [[], [p, p]]:
                with self.assertRaises(ValueError):
                    restore(bad)
            with self.assertRaises(ValueError):
                restore(
                    rows,
                    question="Which insider transactions occurred in January 2024?",
                )
            with self.assertRaises(ValueError):
                restore(rows, {**health, "transaction_window": ["2024-01-01", CUTOFF]})
            # Old journals did not store the formatted path. They still require
            # the same full XML disclosure, quantity and named transaction row.
            legacy = {
                **health,
                "originals": [
                    {k: v for k, v in health["originals"][0].items() if k != "primary"}
                ],
            }
            self.assertEqual(restore(rows, legacy), rows)
            with self.assertRaises(ValueError):
                restore([replace(p, text="unsupported")], legacy)

    def test_officer_search_preserves_officer_dates_instead_of_repeat_board_awards(
        self,
    ):
        index, bodies = [], {}
        for n in range(18):
            stamp = "2024-02-22" if n < 14 else "2024-01-09"
            f = replace(
                TICKET,
                accession=f"0001225208-24-{n:06d}",
                period=stamp,
                available=stamp,
                filed=stamp,
            )
            index.append(row(f, stamp + "T13:00:00Z"))
            root = ET.fromstring(self.raw.replace(b"2024-02-22", stamp.encode()))
            if n < 14:
                role = root.find("reportingOwner/reportingOwnerRelationship")
                role.clear()
                ET.SubElement(role, "isDirector").text = "1"
                root.find(".//transactionCode").text = "A"
                root.find(".//transactionAcquiredDisposedCode/value").text = "A"
            bodies[f.url(CIK, raw=True)] = ET.tostring(root)
        xml = Mock(side_effect=lambda url, **_: bodies[url])
        http = Mock(
            return_value=json.dumps(
                {"cik": CIK, "filings": {"recent": directory(*index)}}
            )
        )
        with tempfile.TemporaryDirectory() as tmp:
            _, health = ownership.search(
                CIK,
                HINTS,
                "What insider sales did the CFO report in Q1 2024?",
                CUTOFF,
                http,
                xml,
                Path(tmp),
            )
        self.assertEqual(xml.call_count, 12)
        self.assertEqual(health["filings_examined"], 12)
        self.assertEqual(len({r["accession"] for r in health["originals"]}), 12)
        self.assertEqual(
            sum(r["filed"] == "2024-01-09" for r in health["originals"]), 4
        )

    def test_classes_joint_filers_footnotes_and_missing_prices(self):
        root = ET.fromstring(self.raw)
        second = ET.fromstring(ET.tostring(root.find("reportingOwner")))
        second.find("reportingOwnerId/rptOwnerName").text = "Second Named Owner"
        root.append(second)
        tx = root.find("nonDerivativeTable/nonDerivativeTransaction")
        tx.find("transactionCoding/transactionCode").text = "F"
        tx.find("transactionAmounts/transactionPricePerShare").clear()
        ET.SubElement(
            tx.find("transactionAmounts/transactionShares"), "footnoteId", {"id": "F1"}
        )
        ET.SubElement(
            root.find("footnotes"), "footnote", {"id": "F1"}
        ).text = "Shares withheld for taxes."
        second_tx = ET.fromstring(ET.tostring(tx))
        second_tx.tag = "derivativeTransaction"
        second_tx.find("transactionCoding/transactionCode").text = "M"
        root.find("derivativeTable").append(second_tx)
        root.find("aff10b5One").text = "0"
        a, b = self.extract(ET.tostring(root))
        self.assertIn("joint filing", a.text)
        self.assertIn("Second Named Owner", a.text)
        self.assertIn("Code F", a.text)
        self.assertIn("[F1] Shares withheld for taxes.", a.text)
        self.assertNotIn("price per unit", a.text)
        self.assertNotIn("10b5-1", a.text)
        self.assertIn("Code M (exercise or conversion)", b.text)
        self.assertEqual(b.locator, "Table II, derivative transaction 1")

    def test_ground_truth_checks_exact_amount_table_and_price_even_inside_bulk_rounding(
        self,
    ):
        (p,) = self.extract(self.raw)
        code = re.search(r"Code ([A-Z])", p.text)
        qty = re.search(r"(75,000) units of (Common Stock) (disposed)", p.text)
        source = {"available": p.available, "raw_url": TICKET.url(CIK, raw=True)}

        def check(p, price, raw=None):
            px = re.search(r"([\d.]+)", price)
            return study.original_matches(
                p.public(),
                source,
                ET.fromstring(self.raw if raw is None else raw),
                qty,
                px,
                code,
            )

        self.assertTrue(check(p, "182.7354"))
        self.assertTrue(
            check(p, "182.7354", self.raw.replace(b"Common Stock", b"Common  Stock"))
        )
        self.assertFalse(
            check(p, "182.7354", self.raw.replace(b"Common Stock", b"Preferred Stock"))
        )
        self.assertFalse(check(p, "182.7355"))
        self.assertFalse(
            check(
                replace(p, locator="Table I, non-derivative transaction 2"), "182.7354"
            )
        )
        self.assertFalse(
            check(replace(p, url=p.url.replace("/19617/", "/1/")), "182.7354")
        )

    def test_real_gateway_with_receipt_resumes_offline_and_other_topics_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            task = Task(QUESTION, CUTOFF)
            item = Search(query=QUESTION, titles=HINTS, filing_terms="Form 4")
            log = []

            def http(url, *, max_bytes):
                log.append(url)
                if url == ownership.REGISTRY:
                    return json.dumps(self.registry).encode()
                if url == ownership.SUBMISSIONS + "CIK0000019617.json":
                    return json.dumps(
                        {"cik": CIK, "filings": {"recent": directory(row())}}
                    ).encode()
                self.assertEqual(url, TICKET.url(CIK, raw=True))
                return self.raw

            gate = PublicGateway(task, folder, folder, http=http)
            gate.library = []
            blank = {
                "request": {"max_date": CUTOFF},
                "sources": [],
                "service_failures": {},
            }
            gate._archive_search = Mock(return_value=blank)
            gate._publisher_record = Mock(
                return_value={"entries": [], "lookups": 0, "failures": {}}
            )
            session = WebSession(task, folder)
            session.gateway = gate
            record = {"corpus_sha256": session.policy, "ticket": task.public()}
            result = session.bind(record, lambda: None)([item], CUTOFF)
            self.assertEqual(result, self.extract(self.raw))
            self.assertEqual(len(log), 3)
            self.assertEqual(
                WebSession(task, folder).bind(record)([item], CUTOFF), result
            )
            self.assertEqual(list(select(result, [QUESTION], CUTOFF).values()), result)
            self.assertEqual(
                list(find_primary({}, result, QUESTION, CUTOFF).values()), result
            )
            self.assertEqual(
                list(find_primary({}, result, QUESTION, "2024-02-20").values()), []
            )
            with patch.object(
                gate,
                "ownership_xml",
                side_effect=AssertionError("unexpected SEC reread"),
            ):
                self.assertEqual(gate([item], CUTOFF), result)
            raw_file = next(folder.glob("sec-ownership-*.xml"))
            raw_file.write_bytes(self.raw + b" ")
            with self.assertRaisesRegex(ValueError, "ownership original changed"):
                WebSession(task, folder).bind(record)([item], CUTOFF)
            found, health = ownership.search(
                CIK, HINTS, QUESTION, CUTOFF, http, http, folder
            )
            self.assertFalse(found)
            self.assertEqual(health["failures"], {TICKET.accession: "ValueError"})
            gate.task = Task("Describe this issuer's shareholder dividend.", CUTOFF)
            before = len(log)
            self.assertEqual(gate([item], CUTOFF), [])
            self.assertEqual(len(log), before)
