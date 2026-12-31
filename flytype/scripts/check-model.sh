#!/bin/bash
# Compare the installed joint decoder against its local PyTorch checkpoint.
set -euo pipefail
cd "$(dirname "$0")/.."
resources="${1:-$HOME/Library/Input Methods/Xiaohe.app/Contents/Resources}"
"${KEYLAB_PYTHON:-python3}" - "$resources" <<'PY'
import json
import subprocess
import sys
import torch
from training.eval.check_transduce import dev_cases, load, search

torch.set_num_threads(1)
model = load("transduce-adapt")
queries = [(left, raw) for _, left, raw, _ in list(dev_cases())[::12]]
assert queries
expected = []
for i in range(0, len(queries), 32):
    expected.extend(search(model, queries[i:i+32]))
payload = "".join(left+"\t"+raw+"\n" for left, raw in queries)
for mode, k in (("--decode", 3), ("--predict", 1)):
    result = subprocess.run(["build/CursorCheck", sys.argv[1], mode], input=payload,
                            text=True, stdout=subprocess.PIPE, check=True)
    actual = map(json.loads, result.stdout.splitlines())
    for i, (a, b) in enumerate(zip(expected, actual, strict=True)):
        if a[:k] != b[:k]:
            raise SystemExit(f"{mode} differs at public sample {i}, {a[:k]} vs {b[:k]}")
    print("PASS", mode, "top", k, len(expected), "inputs")
PY
