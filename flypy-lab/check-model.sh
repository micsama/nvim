#!/bin/bash
set -euo pipefail
checkpoint="$(cd "$1" && pwd)"
cd "$(dirname "$0")"
stage=$(mktemp -d "$PWD/build/verify.XXXXXX")
trap 'rm -rf "$stage"' EXIT
cp cursor/assets/readings.json "$stage/"
cd ../flytype
python3 general/export.py --cursor --checkpoint "$checkpoint" --out "$stage"
.venv/bin/python -m general.eval_cursor --replay "$checkpoint" |
  ../flypy-lab/build/CursorCheck "$stage" --parity
