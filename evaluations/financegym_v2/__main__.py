import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from .evidence import ROOT, fetch
from .pilot import launch, prepare


def offline():
    def deny(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            raise RuntimeError("Network access is disabled for offline verification")

    sys.addaudithook(deny)


def main():
    parser = argparse.ArgumentParser(
        description="ThesisTape research candidate and unpaid verification"
    )
    subs = parser.add_subparsers(dest="action", required=True)
    f = subs.add_parser("fetch", help="download hash-pinned public publisher PDFs")
    f.add_argument("--with-evaluator", action="store_true")
    prep = subs.add_parser(
        "prepare", help="prepare the eight paid-boundary assignments without a provider"
    )
    subs.add_parser("demo", help="run the hand-authored Disney contract example")
    check = subs.add_parser(
        "verify", help="replay historical searches and verify real source witnesses"
    )
    check.add_argument("--output", type=Path)
    pay = subs.add_parser(
        "funded-pilot",
        help="generate the registered eight reports using an explicitly funded pilot",
    )
    for command in (prep, pay):
        command.add_argument(
            "--source-mode",
            choices=("registered", "public-web"),
            default="registered",
            help="use identical pinned editions or let each arm search the dated web",
        )
    for name in ["confirmed-project-cap", "confirmed-credits", "authorized-pilot-usd"]:
        pay.add_argument("--" + name, type=Decimal, required=True)
    pay.add_argument("--registration", required=True)
    args = parser.parse_args()
    if args.action == "fetch":
        fetch()
        if args.with_evaluator:
            fetch(rows=json.loads((ROOT / "evaluator/editions.json").read_bytes()))
        return
    if args.action == "funded-pilot":
        from scripts.sol_provider import project_key

        from .dispatch_trace import MeteredResponses

        obj = launch(
            args.confirmed_project_cap,
            args.confirmed_credits,
            args.authorized_pilot_usd,
            args.registration,
            lambda: MeteredResponses(project_key(ROOT.parents[1] / ".env.local")),
            source_mode=args.source_mode,
        )
    else:
        offline()
        if args.action == "prepare":
            obj = prepare(args.source_mode)
        elif args.action == "demo":
            from .evaluator.contract_demo import demonstrate

            obj = demonstrate()
        else:
            from .evaluator.checks import (
                acceptance,
                pilot_retrieval,
                regressions,
                transfer,
                verify_pilot,
            )
            from .evaluator.contract_demo import demonstrate
            from .history import analyze

            h = analyze()
            obj = {
                "kind": "offline evidence and workflow checks",
                "model_api_calls": 0,
                "history": {k: v for k, v in h.items() if k != "rows"},
                "known_cases": regressions(),
                "transfer": transfer(),
                "locked_transfer": transfer("blind"),
                "pilot_provenance": verify_pilot(),
                "pilot_question_only_retrieval": pilot_retrieval(),
                "disney": demonstrate(),
                "registration": prepare()["assignments"][0]["registration"],
            }
            obj["decision"] = acceptance(obj)
            if args.output:
                args.output.parent.mkdir(exist_ok=True, parents=True)
                args.output.write_text(
                    json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
                )
    print(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
