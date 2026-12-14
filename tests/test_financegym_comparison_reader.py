"""Offline packet integrity and compatibility. Test responses stay in memory."""

import csv
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2.evaluator.repair21 import (
    assessment,
    reader,
    reader_form,
)
from evaluations.financegym_v2.evaluator.repair21 import (
    comparison_reader as comparisons,
)
from evaluations.financegym_v2.evidence import digest
from scripts.sol_baseline import PROJECT_ROOT, json_bytes


def example():
    return {
        "question": 'What changed?</script><img src="bad">',
        "report": "Sales fell this period. [P1, p1](<https://example.org/data>)",
        "cutoff": "2024-10-01",
        "support": {
            "P1": {
                "text": "Revenue fell this quarter. https://example.org/excluded",
                "available": "2024-09-30",
                "url": "https://example.org/data",
                "locator": "p1",
            }
        },
        "criteria": {"pre": ["basis", "cause", "scale", "effect"], "post": []},
    }


def source_panel():
    return {
        f"{study}/{event}/{arm}": (
            example() if event == "A" else {**example(), "report": "", "support": {}}
        )
        for study in comparisons.EXPERIMENTS
        for event in ["A", "B"]
        for arm in ["adaptive", "single"]
    }


def numeric_fixture(rows):
    table = list(csv.reader(StringIO(reader.materials(rows)["scores.csv"].decode())))
    for line in table[1:]:
        line[3:] = [
            "1",
            "Sales fell",
            "P1",
            "Revenue fell",
            "Fictional regression example.",
            "no",
        ]
    out = StringIO()
    csv.writer(out).writerows(table)
    return out.getvalue().encode()


class ComparisonBook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "local"
        source = source_panel()
        reader.prepare(source, self.path)
        self.key = self.path / "private.json"
        seal = digest(self.key.read_bytes())
        p = patch.object(comparisons, "KEY_SHA256", seal)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(comparisons, "originals", return_value=source)
        p.start()
        self.addCleanup(p.stop)
        self.rows, self.groups = assessment.verified_packet(self.path)

    def test_cohort_boundaries_and_zeros(self):
        self.assertEqual(len(self.groups), 6)
        self.assertEqual(sum(map(len, self.groups.values())), 12)
        self.assertEqual(set().union(*self.groups.values()), set(self.rows))
        packet = assessment.check_packet(self.rows, self.groups)
        self.assertEqual(set(packet["delivered_by_cohort"].values()), {1})
        self.assertEqual(packet["returned_sheets_checked"], 0)
        sheet = numeric_fixture(self.rows)
        result = assessment.process(self.rows, self.groups, [sheet])
        self.assertFalse(result["independence_verified"])
        for group in result["sheets"][0]["groups"].values():
            self.assertEqual((group["attempts"], group["missing"]), (2, 1))
            self.assertEqual(group["axes"]["historical"]["zeros"], 6)
            self.assertEqual(group["axes"]["forecast"]["zeros"], 4)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            assessment.process(self.rows, self.groups, [sheet, sheet])

    def test_equivalent_rows_cannot_be_relabelled(self):
        key = json.loads(self.key.read_bytes())
        tags = [i for i, v in key["rows"].items() if not v["report"]]
        ids = key["ids"]
        a, b = tags[:2]
        ids[a], ids[b] = ids[b], ids[a]
        self.key.write_bytes(json_bytes(key))
        with self.assertRaisesRegex(ValueError, "Changed development record"):
            assessment.verified_packet(self.path)

    def test_bad_pairs_or_exposed_unavailable_draft(self):
        ids = json.loads(self.key.read_bytes())["ids"]
        key = next(iter(ids))
        study, _, arm = ids[key].split("/")
        ids[key] = f"{study}/other/{arm}"
        with self.assertRaisesRegex(ValueError, "unmatched"):
            comparisons.groups(ids)
        p = self.path / "for-reader/book.html"
        p.write_bytes(p.read_bytes().replace(b"Unavailable", b"draft"))
        with self.assertRaisesRegex(ValueError, "Changed packet"):
            assessment.verified_packet(self.path)

    def test_interrupted_absence_and_withheld_results(self):
        folder = self.root / "frozen"
        plan = {
            "head": "v0",
            "id": folder.name,
            "workflow": "abc",
            "extra": reader.EXTRA,
            "criteria": {x: example()["criteria"]["pre"] for x in ["A", "B"]},
            "assignments": [],
        }
        record = {"candidate": "v0", "workflow": "abc", "rows": []}
        for i, (name, row) in enumerate(list(source_panel().items())[:4]):
            _, case, arm = name.split("/")
            spec = {
                "question": row["question"],
                "case": case,
                "arm": arm,
                "cutoff": row["cutoff"],
            }
            plan["assignments"].append(spec)
            result = {"state": "withheld", **spec, "memo": "unreleased draft"}
            slot = f"{case}/{arm}"
            path = folder / arm / slot / "result.json"
            path.parent.mkdir(parents=True)
            rec = {"slot": slot, "state": "interrupted"}
            if i != 3:
                path.write_bytes(json_bytes(result))
                rec.update(
                    {"state": "withheld", "result_sha256": digest(path.read_bytes())}
                )
            record["rows"].append(rec)
        panel = comparisons.reconstruct(folder, plan, record)
        self.assertTrue(
            all(not v["report"] and not v["support"] for v in panel.values())
        )
        path.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "Interrupted assignment"):
            comparisons.reconstruct(folder, plan, record)
        path.unlink()
        (folder / "adaptive/A/adaptive/result.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "Changed development record"):
            comparisons.reconstruct(folder, plan, record)

    def test_no_key_no_executable_markup_and_no_overwrites(self):
        html = reader_form.render(self.rows)
        self.assertEqual(
            html, reader_form.render(dict(reversed(list(self.rows.items()))))
        )
        for unsafe in (
            b"<img",
            b"paired-",
            b"/adaptive",
            b"/single",
            b"private.json",
            b"/Users/",
            b"innerHTML",
        ):
            self.assertNotIn(unsafe, html)
        self.assertIn(b"connect-src 'none'", html)
        data = json.loads(html.split(b'id="book">', 1)[1].split(b"</script>", 1)[0])
        self.assertEqual(data["fields"], reader.FIELDS)
        self.assertEqual(len(data["items"]), 60)
        self.assertEqual(set(data["reports"]), set(self.rows))
        self.assertTrue(all(len(i) == 3 for i in data["items"]))
        for key, view in data["reports"].items():
            self.assertEqual(view["original"], self.rows[key]["report"])
            self.assertEqual(view["question"], self.rows[key]["question"])
        p = self.root / "review.html"
        self.assertEqual(reader_form.write(self.rows, self.path, p), digest(html))
        with self.assertRaises(FileExistsError):
            reader_form.write(self.rows, self.path, p)
        with self.assertRaises(ValueError):
            reader_form.write(self.rows, self.path, self.path / "for-reader/extra.html")

    @unittest.skipUnless(shutil.which("node"), "Node needed for response logic")
    def test_offline_response_logic_roundtrip(self):
        verify_response_logic(self.rows)


def verify_response_logic(rows):
    """Exercise the actual pure CSV module without a browser, network or saved marks."""
    html = reader_form.render(rows).decode()
    script = re.search(r'<script id="responseLogic">(.*?)</script>', html, re.DOTALL)[1]
    test = r"""
const assert = require("node:assert/strict");
const book = JSON.parse(require("fs").readFileSync(0, "utf8"));
const api = responseLogic(book);
const rows = api.empty();
assert.throws(() => api.csv(rows));
for (const [i, [key]] of book.items.entries()) {
  const report = book.reports[key];
  const [sentence, [pid]] = report.content.find(([s,ids]) => ids.length);
  const passage = report.sources[pid].parts.find(s => s.trim().length >= 8);
  const item = rows[i] = ["1", sentence, pid, passage, 'In-memory test, "only".\nNo assessment.', "no"];
  assert.equal(api.problem(i,item),"");
  for (const [col,val] of [[0,"5"],[1,"https://"],[2,"__proto__"],[3,"https://"],[4,"short"],[5,"yes"]]) {
    const bad = item.slice();
    bad[col] = val;
    assert.ok(api.problem(i,bad));
  }
}
const draft = {book:book.book, index:0, rows};
assert.deepEqual(api.parse(JSON.stringify(draft)), draft);
for (const bad of [{book:"other"},{index:-1},{rows:[]},{rows:rows.slice(1)}, {rows:rows.map(r=>r.concat("extra"))}])
  assert.throws(() => api.parse(JSON.stringify({...draft, ...bad})));
rows[0][0] = "0";
rows[0][5] = "yes";
process.stdout.write(api.csv(rows));
"""
    raw = subprocess.run(
        ["node", "-e", script + test],
        input=json_bytes(reader_form.payload(rows)),
        check=True,
        capture_output=True,
        timeout=20,
    ).stdout
    _, entries = reader.validated_rows(rows, raw.decode())
    assert entries[0]["material_error"] == "yes" and not entries[0]["source_id"]
    assert len(entries) == 10 * sum(bool(r["report"]) for r in rows.values())
    return len(entries)


class SealedComparison(unittest.TestCase):
    def test_real_book_when_present(self):
        folder = PROJECT_ROOT / "runs/dec13-final/all-blind"
        if not folder.exists():
            self.skipTest("Private review package is absent")
        rows, groups = assessment.verified_packet(folder)
        self.assertEqual(len(rows), 12)
        self.assertEqual(sum(bool(r["report"]) for r in rows.values()), 5)
        self.assertEqual(sum(len(r["support"]) for r in rows.values()), 31)
        checks = assessment.check_packet(rows, groups)
        self.assertEqual(checks["controls"]["positive_locations"], 109)
        self.assertEqual(checks["controls"]["invalid_sheet_rows"], 50)
        self.assertEqual(
            checks["delivered_by_cohort"]["paired-confirmation/adaptive"], 1
        )
        self.assertEqual(checks["delivered_by_cohort"]["paired-retest/single"], 0)
        with self.assertRaises(ValueError):
            assessment.process(rows, groups, [reader.materials(rows)["scores.csv"]])
        if shutil.which("node"):
            self.assertEqual(verify_response_logic(rows), 50)
