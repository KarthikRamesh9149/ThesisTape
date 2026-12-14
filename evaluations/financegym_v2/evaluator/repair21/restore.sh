#!/bin/sh
# Point PYTHON at the frozen interpreter and run from the repository root.
set -eu
umask 077
dest="$PWD/runs/repair21"
mkdir -p "$dest"
for pair in discovery:e295193ade31 extension:69e19672feaf revision:7dffeb8d78f4 challenge:67653aa61774 recovery:999d32bdd727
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
