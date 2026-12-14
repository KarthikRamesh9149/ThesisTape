#!/bin/sh
set -eu
umask 077
P=${PYTHON:-runs/dec12/old/python/bin/python3.12}
export PYTHONHASHSEED=${PYTHONHASHSEED:-5901}
export PYTHONPATH="$PWD/evaluations/financegym_v2/evaluator/no_network:$PWD:$PWD/.venv/lib/python3.12/site-packages"
export PATH="$PWD/runs/dec12/old/poppler/bin:$PATH"
export DYLD_FALLBACK_LIBRARY_PATH="$PWD/runs/dec12/old/poppler/lib:$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/poppler/lib:/usr/lib"
unset OPENAI_API_KEY OPENAI_ADMIN_KEY
out=${1:-runs/repair21/reproduced}
mkdir "$out"
echo rank
"$P" -B -m evaluations.financegym_v2.evaluator.filing_study rank runs/financegym-v2/repair/filings --output "$out"/rank.json
"$P" -B -m evaluations.financegym_v2.evaluator.filing_study compare runs/financegym-v2/repair/filings --baseline runs/financegym-v2/repair/baseline-text.json --candidate "$out"/rank.json --output "$out"/filing-comparison.json
"$P" -B -m evaluations.financegym_v2.evaluator.preparation_audit --aggregate runs/dec12/src/google-research/finance_harness/FinanceGym/financegym/judge/aggregate.py --private-contract runs/financegym-v2/dec12-contract --grades runs/dec12/previous-grade150.json "$out"/filing-comparison.json >"$out"/conformance.json
echo known
"$P" -B -m evaluations.financegym_v2.evaluator.benchmark_audit select "$out"/select.json
"$P" -B -c 'import json;from pathlib import Path; from evaluations.financegym_v2.evaluator.benchmark_audit import score_filings; from scripts.sol_baseline import json_bytes; from evaluations.financegym_v2.evidence import digest;from evaluations.financegym_v2.pilot import registration; import sys; raw=Path(sys.argv[1]).read_bytes(); assert json.loads(raw)["candidate"]==registration(); print(json_bytes({**score_filings(json.loads(raw)),"candidate":registration(),"selection_sha256":digest(raw)}).decode(),end="")' "$out/select.json" >"$out"/known-filings.json
"$P" -B -m evaluations.financegym_v2.evaluator.latest_study >"$out"/latest.json
"$P" -B -m evaluations.financegym_v2.evaluator.release_probe runs/dec12 >"$out"/release-probe.json
echo rehearse
"$P" -B -m evaluations.financegym_v2.evaluator.rehearsal runs/dec12/questions.jsonl "$out"
"$P" -B -m evaluations.financegym_v2.evaluator.source_retry runs/dec12/questions.jsonl "$out"/replay.jsonl runs/dec12/extra-xml >"$out"/source-retry.json
"$P" -B -m evaluations.financegym_v2.evaluator.task_inventory runs/dec12/questions.jsonl "$out"
echo dev
"$P" -B -m evaluations.financegym_v2.evaluator.development_replay runs/financegym-v2/dec12-quality runs/dec12 >"$out"/checks-repeated.json
"$P" -B -m evaluations.financegym_v2.evaluator.development_results --originals runs/financegym-v2/dec12-quality >"$out"/development.json
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.passages runs/financegym-v2/repair/filings runs/dec12/final2/rank.json "$out/rank.json" "$out/filing-comparison.json" >"$out/paired-filings.json"
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.audit runs/repair21 >"$out/audit.json"
echo done
