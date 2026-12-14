"""Replay the Canada retrieval decision and check other Statistics Canada releases without model calls."""

import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from scripts.sol_baseline import json_bytes

from ... import statcan_accounts, workflow
from ...__main__ import offline
from ...evidence import day, digest, find_primary, publisher_bytes
from ...gateway import PublicGateway
from ...web_session import WebSession
from . import diagnose, run

CONTROL = "What changed in Canadian domestic demand according to the latest quarterly accounts?"
# Public issue dates span consecutive vintages, with two additional revised-edition controls.
DATES = (
    "2023-05-31",
    "2023-11-30",
    "2024-02-29",
    "2024-05-31",
    "2024-08-30",
    "2024-11-29",
    "2025-02-28",
    "2025-05-30",
    "2025-08-29",
    "2025-11-28",
)


def source_reader(cache, fetch):
    cache.mkdir(parents=True, exist_ok=True)

    def read(url, *, max_bytes):
        key = digest(url.encode())
        path, status = cache / (key + ".pdf"), cache / (key + ".status")
        if path.is_file():
            raw = path.read_bytes()
        elif status.is_file():
            raise HTTPError(
                url, int(status.read_text()), "Saved publisher status", {}, None
            )
        elif fetch:
            try:
                raw = publisher_bytes(url, max_bytes=max_bytes)
            except HTTPError as error:
                if error.code in (404, 410):
                    status.write_text(str(error.code))
                raise
            path.write_bytes(raw)
        else:
            raise AssertionError(f"Missing downloaded source {url}")
        if len(raw) > max_bytes:
            raise ValueError("Edition exceeds bound")
        return raw

    return read


def lookup(task, transport):
    with TemporaryDirectory() as tmp:
        gate = PublicGateway(task, tmp, None, http=transport)
        passages, problems = gate._accounts(task.cutoff)
        admitted = [
            json.loads(p.read_bytes())
            for p in sorted(Path(tmp).glob("statcan-accounts-*.json"))
        ]
        return passages, admitted, problems


def controls(read):
    rows = []
    for cutoff in DATES:
        task = workflow.Task(CONTROL, cutoff)
        passages, editions, failures = lookup(task, read)
        selected = find_primary({}, passages, task.question, cutoff)
        (period, urls), *_ = statcan_accounts.release_groups(CONTROL, day(cutoff))
        # Measure what happened to the anticipated series, including changed PDF versions.
        raw = read(urls[0], max_bytes=3_000_000)
        row = {
            "cutoff": cutoff,
            "quarter": list(period),
            "first_candidate": urls[0],
            "first_candidate_sha256": digest(raw),
            "admitted": [r["url"] for r in editions],
            "selected_pages": [p.locator for p in selected.values()],
            "quarterly_demand_row_with_headers": any(
                "quarter-to-quarter % change" in p.text
                and "\nFinal domestic demand " in p.text
                for p in selected.values()
            ),
        }
        if not editions:
            from ...evidence import pdf_passages
            from ...gateway import direct_edition

            try:
                pdf_passages(
                    dict(direct_edition(urls[0], cutoff), sha256=digest(raw)), raw
                )
            except ValueError as error:
                row["first_candidate_rejection"] = str(error)
            if urls[0] not in failures:
                raise ValueError("Missing publisher rejection receipt")
        rows.append(row)
    return rows


def unpack(context):
    result = []
    for p in context["passages"].values():
        doc = context.get("source_documents", {}).get(p.get("doc"), {})
        row = {**doc, **p}
        if "url_suffix" in row:
            row["url"] = row["edition"] + row["url_suffix"]
        result.append(row)
    return result


def canada(questions, read):
    prior = diagnose.frozen(questions)
    old = unpack(json.loads(prior["inputs"]["raw"]["input"]))
    record = json.loads((run.RUN / "canada-domestic-demand/team/run.json").read_bytes())
    task = workflow.Task(record["ticket"]["question"], record["ticket"]["cutoff"])
    web = WebSession(task, run.RUN / "canada-domestic-demand/web-team").bind(record)
    accounts, editions, _ = lookup(task, read)
    source = next(r for r in editions if r["date"] == "2025-05-30")
    queries = []
    packets = {}

    def discover(jobs, cutoff):
        queries.extend(j.query for j in jobs)
        return [*web(jobs, cutoff), *accounts]

    class GotWriterInput(Exception):
        pass

    def ask(stage, prompt, limit):
        if stage in {"forecast.analyze", "lead.memo"}:
            packets[stage] = unpack(json.loads(prompt["input"]))
        if stage == "lead.memo":
            raise GotWriterInput
        if stage not in {"orchestrator.plan", "research.evidence", "forecast.analyze"}:
            raise ValueError(f"Unexpected stage {stage}")
        # Fix the historical choices while varying retrieval. No reused forecast is graded.
        return record["calls"][stage]["output"]

    try:
        workflow.research(task, discover, ask, arm="team")
    except GotWriterInput:
        pass
    if packets["forecast.analyze"] != packets["lead.memo"]:
        raise ValueError(
            "The writer received different evidence from the forecast analyst"
        )
    new = packets["lead.memo"]

    def measures(rows):
        direct = [p for p in rows if p["edition"] == source["url"]]

        def witness(url_part, pattern):
            return any(
                url_part in p["edition"]
                and re.search(pattern, p["text"], re.IGNORECASE)
                for p in rows
            )

        return {
            "passages": len(rows),
            "editions": len({p["edition"] for p in rows}),
            "quarterly_source_pages": sorted({p["locator"] for p in direct}),
            "domestic_demand_sentence": any(
                "did not increase for the first time" in p["text"] for p in direct
            ),
            "quarterly_table": any(
                "quarter-to-quarter % change" in p["text"]
                and "\nFinal domestic demand " in p["text"]
                for p in direct
            ),
            "q4_and_q1_demand_values": any(
                re.search(
                    r"(?m)^Final domestic demand\s+-0\.2\s+0\.8\s+0\.7\s+0\.8\s+1\.3\s+-0\.0\s",
                    p["text"],
                )
                and "quarter-to-quarter % change" in p["text"]
                for p in direct
            ),
            "february_monthly_gdp": witness("dq250430a", r"down 0\.2% in February"),
            "building_permits": witness("dq250611b", r"\(-6\.6%\) to \$11\.7 billion"),
            "march_retail_volume": witness(
                "dq250523a", r"in volume terms, retail sales increased 0\.9% in March"
            ),
            "may_unemployment": witness(
                "", r"unemployment rate (?:rose to|reached) 7\.0% in May"
            ),
        }

    return {
        "public_case": run.CASE,
        "cutoff": task.cutoff,
        "queries": queries,
        "source": source,
        "original_writer": measures(old),
        "replayed_writer": measures(new),
        "new_model_calls": 0,
        "released_coverage_on_paid_case": "0/6",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cache", type=Path)
    p.add_argument(
        "--fetch", action="store_true", help="Download missing original public files."
    )
    p.add_argument(
        "--questions", type=Path, help="Also replay the locally saved Canada test."
    )
    args = p.parse_args()
    if not args.fetch:
        offline()
    read = source_reader(args.cache, args.fetch)
    out = {"vintages": controls(read)}
    if args.questions:
        out["canada"] = canada(args.questions, read)
    print(json_bytes(out).decode(), end="")


if __name__ == "__main__":
    main()
