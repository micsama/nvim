#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python_bin="${PYTHON:-python3}"
"$python_bin" -c "import numpy, pypinyin"
for name in prepare base experiment check train_native live export semantic adapt stress demo paced; do
  echo "Running $name"
  "$python_bin" -u "src/$name.py" | tee "results/replay-$name.txt"
done
./run.sh | tee results/replay-swift.txt
