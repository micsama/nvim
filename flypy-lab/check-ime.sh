#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
./app/prepare-rime.sh
xcrun swiftc -O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" -import-objc-header app/Bridge.h app/ContextScorer.swift app/Preferences.swift app/Composition.swift app/FlyEngine.swift app/Check.swift build/Bridge.o build/Encoder.o -framework Accelerate -Lbuild/lib -lrime.1 -Xlinker -rpath -Xlinker @executable_path/lib -o build/Check
build/Check "$@"
