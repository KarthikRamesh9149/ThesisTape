"""Operator-only offline reconstruction of the chip-tariff source packet."""

import argparse
import json
import re
import tempfile
from pathlib import Path

from scripts.run_checkpoint import load_receipt, receipt_path
from scripts.sol_baseline import json_bytes

from .. import federal_register, workflow
from ..evidence import digest
from ..web_session import WebSession, restore_passages

# These hashes identify the original bytes only after discovery nominates an edition.
ORIGINALS = {
    federal_register.edition_url("2024-05-20", "2024-11193"): "0196d1ec5d18f1207ebc224e396290fa371b5dd06ad00ac2c2fbee70b5d73ab8",
    federal_register.edition_url("2024-05-28", "2024-11634"): "df6c9bcd1919428d3cadb9ffc5c15973e091122afb24fe03f38d6312b9318dd9",
}
WITNESSES = {
    "proposed_semiconductor_rate": r"Semiconductors:\s+Increase rate to 50 percent in 2025",
    "annex_classification": r"semiconductor diodes, 8541\.49\.10 other than light-emitting 50% 2025",
    "applicable_calendar": r"increases in 2025 and 2026 be effective January 1 of the corresponding year",
    "effectiveness": r"The effectiveness of the proposed modification in obtaining the elimination of, or in counteracting, China’s acts, policies, and practices related to technology transfer, intellectual property, and innovation\.",
    "economic_effect": r"The effects of the proposed modification on the U\.S\. economy, including consumers\.",
    "classification_scope": r"Whether the tariff subheadings identified for each product and sector adequately cover the products and sectors included in the President’s direction to the U\.S\. Trade Representative\.",
    "higher_rates_qualification": r"With respect to facemasks, medical gloves, syringes and needles, whether the tariff rates should be higher than the proposed rates\.",
}
BASELINE = re.compile(
    r"\bsemiconductor(?:s| imports)?\b[^.;:]{0,130}\bfrom 25\s*(?:%|percent)\s+to 50\s*(?:%|percent)",
    re.IGNORECASE,
)
RECORD = Path(__file__).with_name("web_holdout") / "chip-source-reselection.json"


class PacketReady(Exception):
    def __init__(self, context):
        self.context = context


def research_packet(event_dir, pdf_dir, *, search_supplement=None):
    event_dir, pdf_dir = Path(event_dir), Path(pdf_dir)
    team = event_dir / "team"
    run = json.loads((team / "run.json").read_bytes())
    result_bytes = (team / "result.json").read_bytes()
    if digest(result_bytes) != run["result_sha256"]:
        raise ValueError("Changed original result")
    result = json.loads(result_bytes)
    ticket = run["ticket"]
    task = workflow.Task(ticket["question"], ticket["cutoff"])
    if ticket["case"] != "chip-tariff" or result["state"] != "withheld":
        raise ValueError("Wrong original case or result")
    session = WebSession(task, event_dir / "web-team")
    if session.policy != run["corpus_sha256"]:
        raise ValueError("Changed original gateway policy")
    used, originals = {}, {}

    def ask(stage, prompt, _limit):
        if stage == "forecast.analyze":
            raise PacketReady(json.loads(prompt["input"]))
        if stage not in {"orchestrator.plan", "research.evidence"}:
            raise ValueError("Replay requested an unrecorded stage")
        saved = load_receipt(receipt_path(team, stage))
        row = run["calls"][stage]
        if (
            digest(json_bytes(saved)) != row["receipt_sha256"]
            or saved["request_sha256"] != row["request_sha256"]
            or saved["output"] != row["output"]
        ):
            raise ValueError("Changed original planning or research worklist")
        return saved["output"]

    def fetch(url, **_):
        if url not in ORIGINALS:
            raise ValueError("No verified original cached for requested edition")
        expected = ORIGINALS[url]
        raw = (pdf_dir / (expected + ".pdf")).read_bytes()
        if digest(raw) != expected:
            raise ValueError("Changed government original")
        originals[url] = {"sha256": expected, "bytes": len(raw)}
        return raw

    with tempfile.TemporaryDirectory() as tmp:
        def discover(jobs, cutoff):
            request = {
                "max_date": cutoff,
                "policy": session.policy,
                "jobs": [job.model_dump() for job in jobs],
            }
            key = digest(json_bytes(request))
            if key not in run["web_receipts"] or key in used:
                raise ValueError("Worklist does not match an original distinct search")
            raw = (session.directory / (key + ".json")).read_bytes()
            if digest(raw) != run["web_receipts"][key]:
                raise ValueError("Changed original search receipt")
            envelope = json.loads(raw)
            if envelope["request"] != request or cutoff != task.cutoff:
                raise ValueError("Changed original query or cutoff")
            used[key] = digest(raw)
            passages = restore_passages(envelope, cutoff)
            extra, errors = federal_register.archived_documents(
                passages, task.question, cutoff, Path(tmp), fetch
            )
            if errors:
                raise ValueError("Failed government edition verification")
            for edition, published in {(p.edition, p.available) for p in extra}:
                number = edition.rsplit("/", 1)[-1].removesuffix(".pdf")
                nominated = sorted({
                    (p.available, p.edition) for p in passages
                    if p.kind == "wayback"
                    and (match := federal_register.ARCHIVED_DOCUMENT.fullmatch(p.edition))
                    and match["number"] == number
                    and published == "-".join(match[k] for k in ("year", "month", "day"))
                })
                if not nominated:
                    raise ValueError("No original search lead for the selected government edition")
                originals[edition]["document_number"] = number
                originals[edition]["publication_date"] = published
                originals[edition].setdefault("archive_lead", nominated[0][1])
                originals[edition].setdefault("capture_date", nominated[0][0])
            known = set(passages)
            supplement = search_supplement(task.question, cutoff) if search_supplement else ()
            return [*passages, *(p for p in extra if p not in known), *supplement]

        try:
            workflow.research(task, discover, ask, arm="team")
        except PacketReady as finished:
            context = finished.context
        else:
            raise ValueError("Did not reach pre-forecast evidence packet")

    if len(used) != 2 or set(originals) != set(ORIGINALS):
        raise ValueError("Expected both original searches to lead to the two government editions")
    packet = {}
    for pid, row in context["passages"].items():
        entry = dict(row)
        if "doc" in entry:
            entry.update(context["source_documents"][entry.pop("doc")])
            if "url_suffix" in entry:
                entry["url"] = entry["edition"] + entry.pop("url_suffix")
        packet[pid] = entry
    return run, result, used, originals, packet


def compare(event_dir, pdf_dir):
    run, result, used, originals, packet = research_packet(event_dir, pdf_dir)
    ticket = run["ticket"]
    witnesses = {}
    for name, pattern in WITNESSES.items():
        matches = [
            (len(p["text"]), pid, p["url"], m[0])
            for pid, p in packet.items()
            if p["edition"] in originals
            and (m := re.search(pattern, p["text"], re.IGNORECASE))
        ]
        if not matches:
            raise ValueError(f"Missing primary-source passage for {name}")
        _, pid, url, quote = min(matches)
        witnesses[name] = {"passage": pid, "url": url, "quote": quote}

    return {
        "case": ticket["case"], "cutoff": ticket["cutoff"], "question": ticket["question"],
        "method": "Replay the two dated searches and the original planner and researcher worklists through the current selector. Open only official editions nominated by the archived leads. Stop before the forecast call. No later repair receipt, grader input, new model judgment, or external baseline source enters the packet. Original page-open IDs are replayed against the newly ranked initial packet.",
        "original": {
            "state": result["state"], "result_sha256": run["result_sha256"],
            "evidence_passages": len(result["evidence"]),
            "selected_target_government_editions": sorted({p["edition"] for p in result["evidence"].values()} & set(originals)),
            "withholding_keys": sorted(result["reasons"]),
        },
        "model_api_calls": 0,
        "search_receipts": used,
        "excluded_later_receipt": sorted(set(run["web_receipts"]) - set(used)),
        "original_government_editions": originals,
        "candidate": {
            "evidence_passages": len(packet), "packet_sha256": digest(json_bytes(packet)),
            "witnesses": witnesses,
            "explicit_from_25_to_50_witness": any(BASELINE.search(p["text"]) for p in packet.values()),
        },
        "limits": [
            "The candidate passages support a proposed rate, schedule and consultation topics. They do not establish that the final decision would match the proposal.",
            "The invitation to consider a higher rate explicitly names certain medical products. Its general questions address effectiveness, economic effects and product classification.",
            "A separate 14 May 2024 White House fact sheet explicitly identifies the prior semiconductor rate. This operator cross-check was absent from the packet. A separate generic historical archive search did not retrieve the official fact sheet.",
            "A source-selection result does not establish that a new report would be released, correctly written or independently awarded points."
        ],
        "external_baseline_crosscheck_excluded": "https://bidenwhitehouse.archives.gov/briefing-room/statements-releases/2024/05/14/fact-sheet-president-biden-takes-action-to-protect-american-workers-and-businesses-from-chinas-unfair-trade-practices/",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event_dir", type=Path)
    parser.add_argument("pdf_dir", type=Path, help="hash-addressed copies of the two original PDFs")
    parser.add_argument("--check", action="store_true", help="compare with the saved evaluator-only record")
    args = parser.parse_args()
    raw = json_bytes(compare(args.event_dir, args.pdf_dir))
    if args.check:
        if RECORD.read_bytes() != raw:
            raise SystemExit("Mismatch with the frozen source re-selection record")
        print("Reproduced the frozen chip source re-selection record.")
    else:
        print(raw.decode(), end="")


if __name__ == "__main__":
    main()
