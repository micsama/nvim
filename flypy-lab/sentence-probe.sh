#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
xcrun swiftc -O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" -import-objc-header app/Bridge.h app/{ContextScorer,Preferences,Composition,FlyEngine,SentenceProbe}.swift build/Bridge.o build/Encoder.o -framework Accelerate -Lbuild/lib -lrime.1 -Xlinker -rpath -Xlinker @executable_path/lib -o build/SentenceProbe
build/SentenceProbe < ../flytype/sentence/cases.tsv
