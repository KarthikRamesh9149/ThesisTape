import json
import unittest
from copy import deepcopy

from evaluations.financegym_v2.prompt_packet import pack_prompt
from scripts.sol_baseline import json_bytes


class PromptPacketTests(unittest.TestCase):
    def prompt(self, passages=None):
        payload = {"question": "What changed?", "cutoff": "2023-02-15"}
        if passages is not None:
            payload["passages"] = passages
        return {
            "instructions": "Check all quoted evidence.",
            "input": json_bytes(payload).decode(),
            "model": "fixed",
        }

    def row(self, n):
        edition = "https://example.org/quarterly-releases/february2023.pdf"
        return {
            "text": f"Capital: €2.4 billion\n  line {n}.",
            "locator": f"p. {n}",
            "title": "2023 quarterly results and management discussion",
            "available": "2023-02-15",
            "kind": "publisher_pdf",
            "publisher": "Issuer",
            "edition": edition,
            "url": edition + f"#page={n}",
            "proof": {"verified": True},
        }

    def test_roundtrip_preserves_witnesses_metadata_urls_and_instructions(self):
        passages = {f"P{n}": self.row(n) for n in range(1, 11)}
        passages["P2"]["url"] = "https://archive.example.org/other-view#2"
        passages["P3"]["available"] = "2023-02-14"
        original = self.prompt(passages)
        before = deepcopy(original)
        packed = pack_prompt(original)
        self.assertEqual(original, before)
        self.assertTrue(packed["instructions"].startswith(original["instructions"]))
        self.assertEqual(packed["model"], original["model"])
        context = json.loads(packed["input"])
        documents = context.pop("source_documents")
        self.assertEqual(len(documents), 2)
        for entry in context["passages"].values():
            shared = documents[entry.pop("doc")]
            if "url_suffix" in entry:
                entry["url"] = shared["edition"] + entry.pop("url_suffix")
            entry.update(shared)
        self.assertEqual(context, json.loads(original["input"]))
        self.assertLess(len(json_bytes(packed)), len(json_bytes(original)))
        self.assertEqual(pack_prompt(packed), packed)

    def test_planning_and_empty_evidence_remain_byte_identical(self):
        for passages in (None, {}):
            prompt = self.prompt(passages)
            self.assertIs(pack_prompt(prompt), prompt)

    def test_existing_schemas_and_tiny_packets_preserve_original_fields(self):
        for row in (self.row(1), {"doc": "preexisting", "text": "specimen"}):
            original = self.prompt({"P1": row})
            packed = pack_prompt(original)
            self.assertEqual(packed["instructions"], original["instructions"])
            self.assertEqual(json.loads(packed["input"]), json.loads(original["input"]))


class ReviewPacketTests(unittest.TestCase):
    def test_fragment_compression_preserves_custom_anchors_and_exact_review(self):
        from evaluations.financegym_v2.prompt_packet import compact_links, review_text
        from scripts.focused_archive import anchored

        ctx = self.create()
        for pid, row in ctx["passages"].items():
            if pid == "P3":
                continue
            text = f"Quarterly shipments {pid} increased by €84 million following early orders in May. Prices also rose in June, while domestic traffic softened."
            url = anchored({"url": row["edition"], "proof": {}}, text)["url"]
            if pid == "P4":
                url += "-custom"
            ctx["exact_memo"] = ctx["exact_memo"].replace(
                "<" + row["url"] + ">", "<" + url + ">"
            )
            row.update(text=text, url=url)
        packed = pack_prompt(
            {
                "model": "fixed",
                "input": json_bytes(ctx).decode(),
                "instructions": "Review.",
            }
        )
        before = deepcopy(packed)
        smaller = compact_links(packed)
        self.assertEqual(packed, before)
        self.assertLess(len(json_bytes(smaller)), len(json_bytes(before)))
        self.assertEqual(compact_links(smaller), smaller)
        after = json.loads(smaller["input"])
        self.assertEqual(review_text(after), ctx["exact_memo"])
        self.assertTrue(after["passages"]["P1"]["text_link"])
        self.assertTrue(after["passages"]["P4"]["url_suffix"].endswith("-custom"))
        self.assertEqual(after["passages"]["P3"]["url"], ctx["passages"]["P3"]["url"])
        self.assertEqual(after["item_text"], ctx["item_text"])

    def create(self):
        rows = {f"P{i}": PromptPacketTests().row(i) for i in range(1, 8)}
        rows["P3"]["url"] = "https://archive.example.org/quarter?edition=v1#location"
        claim = "Retail volumes rose in March while domestic investment remained weak."
        other = "Employment gains partly offset the rise in unemployment."
        items = {
            "R1": [claim, other],
            "base_case": ["If permits stay weak, construction spending could decline."],
        }
        memo = "# Memo\n\n" + claim
        for k, row in rows.items():
            memo += f" [{k}, {row['locator']}](<{row['url']}>)"
        memo += "\n\n" + other + "\n\n" + items["base_case"][0]
        ctx = {
            "exact_memo": memo,
            "item_text": items,
            "passages": rows,
            "needs": {
                "R1": {
                    "anchor": "retail volumes",
                    "question": "What do the volumes imply?",
                    "search": {"query": "Retail data"},
                }
            },
        }
        return ctx

    def pack(self, ctx):
        prompt = {
            "model": "fixed",
            "instructions": "Grade the complete memo.",
            "input": json_bytes(ctx).decode(),
        }
        return json.loads(pack_prompt(prompt)["input"])

    def test_review_reconstructs_every_word_link_and_item_in_order(self):
        from evaluations.financegym_v2.prompt_packet import review_text

        ctx = self.create()
        packed = self.pack(ctx)
        self.assertIn("memo_layout", packed)
        self.assertIn("⟦R1.2⟧", packed["memo_layout"])
        self.assertIn("[P3, p. 3][P3]", packed["memo_layout"])
        self.assertEqual(review_text(packed), ctx["exact_memo"])
        self.assertEqual(packed["item_text"], ctx["item_text"])
        self.assertEqual(
            packed["needs"]["R1"],
            {k: v for k, v in ctx["needs"]["R1"].items() if k != "search"},
        )
        self.assertEqual(
            {k: v["text"] for k, v in packed["passages"].items()},
            {k: v["text"] for k, v in ctx["passages"].items()},
        )

    def test_ambiguous_literals_and_swapped_source_urls_are_never_rewritten(self):
        from evaluations.financegym_v2.prompt_packet import review_text

        ctx = self.create()
        ctx["item_text"]["R2"] = ctx["item_text"]["R1"][:1]
        ctx["exact_memo"] += "\n[P1, p. 2](<https://incorrect.example.org>)"
        packed = self.pack(ctx)
        self.assertEqual(review_text(packed), ctx["exact_memo"])
        self.assertIn(ctx["item_text"]["R1"][0], packed["memo_layout"])
        self.assertIn("https://incorrect.example.org", packed["memo_layout"])
        for literal in ("⟦R1.1⟧", "[P1, p. 1][P1]"):
            c = {**ctx, "exact_memo": ctx["exact_memo"] + literal}
            self.assertEqual(self.pack(c)["exact_memo"], c["exact_memo"])


class ReviewBillingTests(unittest.TestCase):
    def make(self, n=16):
        from evaluations.financegym_v2.model_meter import ASTRA_63

        ctx = ReviewPacketTests().create()
        rows = {f"P{i}": PromptPacketTests().row(i) for i in range(1, n + 1)}
        for i, row in enumerate(rows.values()):
            row["text"] += (
                " The source recorded a change in reported service volume." * 7
            )
            if i >= 16:
                row.update(
                    edition="https://example.org/new", url="https://example.org/new"
                )
        ctx.update(passages=rows, cutoff="2023-02-16")
        prompt = {
            "model": ASTRA_63,
            "instructions": "Grade",
            "input": json.dumps(ctx),
            "text": {"format": {"name": "Review"}},
        }
        return pack_prompt(prompt)

    def test_stable_evidence_full_text_and_exact_replay(self):
        from evaluations.financegym_v2 import model_meter as meter
        from evaluations.financegym_v2.prompt_packet import review_request, review_text

        prompt = self.make()
        copy = deepcopy(prompt)
        wire = review_request("review.initial", prompt)
        self.assertEqual(copy, prompt)
        self.assertEqual(len(wire["input"]), 1)
        self.assertEqual(wire["input"][0]["role"], "user")
        parts = wire["input"][0]["content"]
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["prompt_cache_breakpoint"], {"mode": "explicit"})
        self.assertNotIn("prompt_cache_breakpoint", parts[1])
        self.assertNotIn("memo_layout", parts[0]["text"])
        self.assertNotIn("item_text", parts[0]["text"])
        self.assertNotIn("question", parts[0]["text"])
        self.assertEqual(
            json.loads("".join(x["text"] for x in parts)), json.loads(prompt["input"])
        )
        revised = self.make(23)
        ctx = json.loads(revised["input"])
        ctx["item_text"]["R1"][0] = "Changed claim."
        revised["input"] = json.dumps(ctx)
        changed = review_request("review.recheck", revised)["input"][0]["content"]
        self.assertEqual(parts[0], changed[0])
        self.assertNotEqual(parts[1], changed[1])
        rebuilt = json.loads("".join(x["text"] for x in changed))
        self.assertEqual(rebuilt, ctx)
        self.assertIn("Changed claim.", review_text(rebuilt))
        payload = meter.generation_request(wire, max_output_tokens=2700)
        call = {
            "request_sha256": meter.fingerprint(json_bytes(payload)),
            "output": "ok",
            "model": prompt["model"],
            "max_output_tokens": 2700,
        }
        self.assertFalse(payload["store"])
        self.assertEqual(
            payload["prompt_cache_options"], {"mode": "explicit", "ttl": "30m"}
        )
        self.assertEqual(
            meter.recorded_output(call, "review.initial", prompt, 2700), "ok"
        )
        with self.assertRaisesRegex(meter.CaseError, "fingerprint"):
            meter.recorded_output(call, "review.initial", revised, 2700)

    def test_no_breakpoint_for_other_stages_short_or_future_inputs(self):
        from evaluations.financegym_v2.prompt_packet import review_request

        p = self.make()
        for stage in ("lead.memo", "review.recheck.format", "forecast.analyze"):
            self.assertIs(review_request(stage, p), p)
        for other in (
            self.make(15),
            {**p, "text": {"format": {"name": "RecoveryReview"}}},
            {**p, "input": p["input"].replace("2023-02-16", "2023-01-01")},
            {**p, "input": p["input"].replace("https://", "http://")},
        ):
            self.assertIs(review_request("review.initial", other), other)
