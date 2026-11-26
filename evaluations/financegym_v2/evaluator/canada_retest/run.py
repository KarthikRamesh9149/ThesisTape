"""Launch or replay the single registered Canada development regression."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from evaluations.financegym_v2 import batch, pilot, test_spend
from evaluations.financegym_v2.evaluator import consequence_study, paired_web_test
from evaluations.financegym_v2.evaluator.final_web_holdout import isolated
from evaluations.financegym_v2.evidence import digest
from evaluations.financegym_v2.workflow import Task, first_request
from scripts.sol_baseline import json_bytes

HERE = Path(__file__).parent
CASE = "6a03ef0efa21f81d852c0b27"
CAP = Decimal("0.094")
RUN = test_spend.RUNS / "nov26/canada-retest-pilot"


def prepare(questions):
    raw = questions.read_bytes()
    if digest(raw) != consequence_study.PUBLIC_SHA:
        raise ValueError("Public question file fingerprint changed")
    (row,) = [
        r for line in raw.splitlines() if (r := json.loads(line))["task_id"] == CASE
    ]
    if row["cutoff"] != "2025-06-17":
        raise ValueError("Unexpected cutoff")
    task = Task(row["question"], row["cutoff"])
    ticket = {
        **row,
        "case": "canada-domestic-demand",
        "event": CASE,
        "arm": "team",
        "source_mode": "public-web",
        "cap_usd": str(CAP),
        "first_request_sha256": digest(json_bytes(first_request(task, "team"))),
    }
    plan = {
        "workflow": pilot.registration(),
        "ticket_sha256": digest(json_bytes(ticket)),
        "maximum_usd": str(CAP),
        "dataset_sha256": digest(raw),
        "file_sha256": {
            p.name: digest(p.read_bytes())
            for p in (
                HERE / "protocol.md",
                HERE.parent / "editorial/criteria.md",
                Path(__file__),
                Path(paired_web_test.__file__),
                Path(batch.__file__),
            )
        },
    }
    reg = digest(json_bytes(plan))
    return {
        **plan,
        "registration": reg,
        "assignments": [{**ticket, "registration": reg}],
    }


def launch(questions, registration, approval, provider):
    # Same locked accounting and resume path used by the four-event prospective study.
    runner = isolated(paired_web_test)
    runner.prepare = lambda: prepare(questions)
    runner.CAP = runner.MAX = CAP
    return runner.launch(
        registration, approval, provider, folder=RUN, witness=HERE / "admission.json"
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "funded-run", "replay"])
    p.add_argument("questions", type=Path)
    p.add_argument("--registration")
    p.add_argument("--authorized-usd", type=Decimal)
    args = p.parse_args()
    registration = prepare(args.questions)
    if args.action == "prepare":
        result = registration
    elif args.action == "replay":
        _, restored = paired_web_test.inspect(
            RUN, registration, HERE / "admission.json"
        )
        ((_, _, meter, outcome),) = restored
        if meter is None or outcome is None:
            raise ValueError("No terminal Canada assignment to replay")
        result = {
            "outcome": outcome,
            "settled_usd": str(meter.spent),
            "calls": len(meter.record["calls"]),
        }
    else:
        from scripts.sol_provider import OpenAIResponses, project_key

        result = launch(
            args.questions,
            args.registration,
            args.authorized_usd,
            lambda: OpenAIResponses(
                project_key(test_spend.RUNS.parents[1] / ".env.local")
            ),
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
