#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -z "${PYTHON:-}" ]] && ! python3 -c "import pypinyin" 2>/dev/null && [[ -x "$HOME/.venvs/base/bin/python3" ]]; then PYTHON="$HOME/.venvs/base/bin/python3"; fi
"${PYTHON:-python3}" app/probe.py > build/probe.tsv
BASIC_ONLY=1 ./app/prepare-rime.sh
xcrun swiftc -O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" -import-objc-header app/Bridge.h app/{ContextScorer,Preferences,Composition,FlyEngine,Probe}.swift build/Bridge.o build/Encoder.o -framework Accelerate -Lbuild/lib -lrime.1 -Xlinker -rpath -Xlinker @executable_path/lib -o build/Probe
awk '$1 != "mdn2"' build/probe.tsv | build/Probe build/compiled > build/before.tsv
./app/prepare-rime.sh
build/Probe build/compiled < build/probe.tsv > build/after.tsv
python3 app/compare.py build/before.tsv build/after.tsv | tee results/probe.txt
