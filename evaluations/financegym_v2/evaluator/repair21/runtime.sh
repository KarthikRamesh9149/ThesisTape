#!/bin/sh
set -eu
unset OPENAI_API_KEY OPENAI_ADMIN_KEY
export PYTHONHASHSEED=5901
base=$PWD; out="$PWD/runs/repair21/${1:?New timing folder name required}"
mkdir -m700 "$out" "$out/entry"
git archive -o "$out/tree.tar" 641222389c3c2050afad192c92da1fe311ff2dba scripts evaluations
tar -xf "$out/tree.tar" -C "$out/entry"
export PATH="$PWD/runs/dec12/old/poppler/bin:$PATH"
export DYLD_FALLBACK_LIBRARY_PATH="$PWD/runs/dec12/old/poppler/lib:$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/poppler/lib:/usr/lib"
for mode in entry current; do
 if [ "$mode" = entry ]; then cd "$out/entry"; else cd "$base"; fi
 export PYTHONPATH="$base/evaluations/financegym_v2/evaluator/no_network:$PWD:$base/.venv/lib/python3.12/site-packages"
 /usr/bin/time -p "$base/runs/dec12/old/python/bin/python3.12" -B -m evaluations.financegym_v2.evaluator.filing_study rank "$base/runs/financegym-v2/repair/filings" --output "$out/$mode.json" 2>"$out/$mode.log" || { tail "$out/$mode.log"; exit 1; }
 echo "$mode"; cat "$out/$mode.log"
done
cmp "$out/entry.json" "$base/runs/dec12/final2/rank.json"
cmp "$out/current.json" "$base/runs/repair21/verified/rank.json"
