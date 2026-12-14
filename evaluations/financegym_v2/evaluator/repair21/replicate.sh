#!/bin/sh
# Use only with the original operator archive. No fetch, paid or submission path.
set -eu
umask 077
out=${1:?Pass a new output directory under runs/repair21}
case "$out" in runs/repair21/*) ;; *) exit 2 ;; esac
test ! -e "$out"
P=${PYTHON:-runs/dec12/old/python/bin/python3.12}
export PYTHONHASHSEED=${PYTHONHASHSEED:-5901}
export PYTHONPATH="$PWD/evaluations/financegym_v2/evaluator/no_network:$PWD:$PWD/.venv/lib/python3.12/site-packages"
export PATH="$PWD/runs/dec12/old/poppler/bin:$PATH"
export DYLD_FALLBACK_LIBRARY_PATH="$PWD/runs/dec12/old/poppler/lib:$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/poppler/lib:/usr/lib"
unset OPENAI_API_KEY OPENAI_ADMIN_KEY
src=evaluations/financegym_v2/evaluator/repair21
proof=evaluations/financegym_v2/research/repair21
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.verify
PYTHON="$P" sh "$src"/restore.sh
PYTHON="$P" sh "$src"/operator.sh "$out"
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.compare runs/repair21 >"$out"/compare.json
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.stress >"$out"/stress.json
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.diagnostics runs/repair21 >"$out"/diagnostics.json
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.reach runs/repair21 >"$out"/reach.json
"$P" -B -m evaluations.financegym_v2.evaluator.repair21.operands runs/dec12/final2/rank.json "$out"/rank.json >"$out"/operands.json
"$P" -B -m evaluations.financegym_v2.evaluator.paired_web_replay >"$out"/review-replay.json
"$P" -B -m evaluations.financegym_v2.evaluator.cross_domain_check verify runs/financegym-v2/nov26/cross-domain-reference-sources >"$out"/transfer-sources.json
"$P" -B -m evaluations.financegym_v2.evaluator.review_witnesses >"$out"/witnesses.json
"$P" -B -m evaluations.financegym_v2.evaluator.forecast_handoff_replay >"$out"/forecast.json
"$P" -B -m evaluations.financegym_v2.evaluator.policy_move_replay >"$out"/policy.json
"$P" -B -m evaluations.financegym_v2.evaluator.public_cost >"$out"/legacy-cost.json
"$P" -B -m evaluations.financegym_v2.evaluator.paired_source_replay runs/financegym-v2/nov26/paired-source-transport >"$out"/paired.json
"$P" -B -m evaluations.financegym_v2 verify --output "$out"/offline-current.json
for f in audit paired-filings rehearsal filing-comparison known-filings latest release-probe source-retry conformance distribution offline-current witnesses paired transfer-sources forecast policy review-replay diagnostics reach stress compare operands; do
    cmp "$out/$f.json" "$proof/$f.json"
done
echo 'Matched all 22 operator summaries'
