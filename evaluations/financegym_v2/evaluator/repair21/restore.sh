#!/bin/sh
# Point PYTHON at the frozen interpreter and run from the repository root.
set -eu
umask 077
dest="$PWD/runs/repair21"
mkdir -p "$dest"
for pair in discovery:92d29cd extension:c524f44 revision:e75bf94 challenge:ddad0ad recovery:2fa3705
do
 name="${pair%:*}"
 sha="${pair#*:}"
 folder="$dest/$name"
 mkdir -p "$folder"
 git archive -o "$folder/sources.tar" "$sha" scripts evaluations/financegym_v2
 tar -xf "$folder/sources.tar" -C "$folder"
 PYTHONPATH="$PWD/evaluations/financegym_v2/evaluator/no_network:$folder:$PWD:$PWD/.venv/lib/python3.12/site-packages" \
 "$PYTHON" -B evaluations/financegym_v2/evaluator/repair21/capture.py "$name" "$PWD/runs/financegym-v2/dec12-quality" "$dest/$name.json"
done
