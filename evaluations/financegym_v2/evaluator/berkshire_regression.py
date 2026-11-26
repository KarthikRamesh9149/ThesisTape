"""Exercise review-directed arithmetic on the withheld a35280e Berkshire public-web report."""

import json

from scripts.disney_hulu_case import read_saved_file
from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import calculations, test_spend, workflow
from ..__main__ import offline
from ..evidence import Passage, digest
from ..web_session import validate_passages

REGISTRATION = "0e7bc6e54e1a8be44a392c1db5d10bd9b198eeb8d19e084b82a242553e684c23"
CHECKPOINT = "544b71993231edcd693dae049e9b3f0822768cdaaeac810404aafe4f842b6238"
PDF = "1aa4f06fb60468c3f1823450f27c87fded77b9ce0762f90ae2a7bc25e4bf4e24"
# Each literal names a printed 2024/2023 second-quarter cell, in page two's dollar-millions table.
OPERATIONS = (
    ("ratio_percent", "underwriting share", "%", "P2:2,263", "P20:11,598"),
    (
        "subtract",
        "change in underwriting earnings",
        "$ million",
        "P2:2,263",
        "P2:1,247",
    ),
    (
        "subtract",
        "change in operating earnings",
        "$ million",
        "P20:11,598",
        "P20:10,043",
    ),
    (
        "ratio_percent",
        "underwriting contribution to operating earnings growth",
        "%",
        "C2",
        "C3",
    ),
)


def _verified_calculations(packet):
    specs = [
        dict(zip(("operator", "metric", "unit", "left", "right"), x, strict=True))
        for x in OPERATIONS
    ]
    plan = calculations.Plan(operations=specs)
    values, errors = calculations.compile_plan(plan.operations, packet, None)
    if errors or set(values) != {"C1", "C2", "C3", "C4"}:
        raise ValueError(
            f"Original operand packet failed the arithmetic verifier: {errors}"
        )
    return values


def evaluate(record, result, passages):
    """Pass the union of verified original searches as Passage instances or serialized passages."""
    if (
        digest(json_bytes(record)) != CHECKPOINT
        or digest(json_bytes(result)) != record["result_sha256"]
    ):
        raise ValueError(
            "Expected the exact archived Berkshire public-web checkpoint and result"
        )
    task = workflow.Task(result["question"], result["cutoff"])
    evidence = {k: Passage(**v) for k, v in result["evidence"].items()}
    pool = {p if isinstance(p, Passage) else Passage(**p) for p in passages}
    validate_passages(pool, task.cutoff)
    if not set(evidence.values()) <= pool:
        raise ValueError(
            "Original reviewed evidence missing from the supplied web receipts"
        )
    initial = record["calls"]["review.initial"]
    review = workflow.Review.model_validate_json(initial["output"])
    history = result["history"][0]
    inputs = digest(json_bytes([task.public(), result["needs"], result["evidence"]]))
    if review.model_dump() != history["review"] or inputs != history["inputs_sha256"]:
        raise ValueError(
            "First paid reviewer or its exact source packet differs from the recorded history"
        )
    needs = {k: workflow.Need(**v) for k, v in result["needs"].items()}
    targets, packet = workflow.reviewed_math(review, needs, evidence, task.cutoff)
    if "R2" not in targets or not {"P2", "P20"} <= set(packet):
        raise ValueError(
            "Current repair route lost the original underwriting obligation or its two table rows"
        )
    values = _verified_calculations(packet)
    patch = json.loads(record["calls"]["lead.revise"]["output"])
    original = next(a for a in patch["answers"] if a["need"] == "R2")["claims"][0]
    refs = [
        r
        for r in original["citations"]
        if (r["passage"] == "P2" and "2,263" in r["quote"] and "1,247" in r["quote"])
        or (r["passage"] == "P20" and "11,598" in r["quote"] and "10,043" in r["quote"])
    ]
    if {r["passage"] for r in refs} != {"P2", "P20"}:
        raise ValueError("Original writer did not cite both table rows")
    claim = workflow.Claim(
        mode="fact",
        text="Insurance underwriting accounted for {{C1}}% of operating earnings and {{C4}}% of the increase from a year earlier.",
        citations=refs,
    )
    sources = {k: {**v, "proof": {"locator": v["locator"]}} for k, v in packet.items()}
    compiled = workflow.compile_claim(claim, task, sources, values)
    return {
        "case": record["ticket"]["case"],
        "registration": REGISTRATION,
        "original_commit": "a35280e",
        "original_state": result["state"],
        "original_calls": [
            stage for event, stage in record["events"] if event == "reserve"
        ],
        "original_settled_usd": record["estimated_model_cost_usd"],
        "original_withholding_reasons": result["reasons"]["R2"],
        "original_checkpoint_sha256": CHECKPOINT,
        "original_result_sha256": record["result_sha256"],
        "first_paid_review": {
            "request_sha256": initial["request_sha256"],
            "receipt_sha256": initial["receipt_sha256"],
            "input_packet_sha256": inputs,
            "reviewed_memo_sha256": history["reviewed_sha256"],
        },
        "original_search_receipts": record["web_receipts"],
        "matched_reviewed_passages": len(evidence),
        "new_route": {
            "obligations": targets,
            "operand_passages": list(packet),
            "operand_packet_sha256": digest(json_bytes(packet)),
        },
        "original_table_witnesses": [
            {
                **r,
                "available": packet[r["passage"]]["available"],
                "url": packet[r["passage"]]["url"],
                "locator": packet[r["passage"]]["locator"],
                "passage_sha256": digest(json_bytes(packet[r["passage"]])),
                "quote_sha256": digest(r["quote"].encode()),
            }
            for r in refs
        ],
        "evaluator_authored_operations": values,
        "evaluator_authored_compiled_claim": compiled["text"],
        "new_provider_calls": 0,
        "new_release_decision": None,
        "new_reader_grade": None,
    }


def audit(root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    """Verify private usage receipts, search envelopes and locally retrieved PDF before evaluation."""
    folder = root / "nov26" / f"web-{REGISTRATION}-pilot" / "berkshire-2024q2" / "team"
    key, charge = test_spend._charge(folder, root)
    if (
        test_spend._archived(archive).get(key) != charge
        or charge["evidence_sha256"] != CHECKPOINT
    ):
        raise ValueError("Live private receipts differ from the portable charge audit")
    record = load(folder / "run.json")
    source = folder.parent / "web-team"
    if digest(read_saved_file(source / (PDF + ".pdf"))) != PDF:
        raise ValueError("Berkshire primary PDF bytes changed")
    passages = []
    for key, expected_hash in record["web_receipts"].items():
        raw = read_saved_file(source / (key + ".json"))
        envelope = json.loads(raw)
        request = envelope["request"]
        if (
            digest(raw) != expected_hash
            or digest(json_bytes(request)) != key
            or request["policy"] != record["corpus_sha256"]
            or request["max_date"] != record["ticket"]["cutoff"]
        ):
            raise ValueError("Original public-web receipt or cutoff changed")
        passages.extend(envelope["passages"])
    return {
        **evaluate(record, load(folder / "result.json"), passages),
        "original_publisher_pdf_sha256": PDF,
    }


if __name__ == "__main__":
    offline()
    print(json.dumps(audit(), indent=2))
