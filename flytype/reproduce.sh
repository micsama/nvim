#!/bin/bash
# Run in this folder. Regenerates the named checkpoints and results.
set -euo pipefail
cd "$(dirname "$0")"
py=.venv/bin/python
"$py" prepare.py
for size in tiny small base; do
    "$py" train.py --size "$size" --epochs 8
done
"$py" train.py --size tiny --raw --epochs 8
"$py" evaluate.py tiny tiny-raw small base --noise
"$py" evaluate.py tiny small base --bits 8 4
"$py" paced.py
"$py" stream.py --bench
"$py" stream.py --bits 8 --bench
"$py" check.py
