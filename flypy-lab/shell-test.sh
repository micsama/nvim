#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p bin
xcrun swiftc -swift-version 6 -O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" shell/Engine.swift shell/main.swift -o bin/ShellTest
bin/ShellTest
xcrun swiftc -swift-version 6 -O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" shell/Engine.swift shell/Strip.swift shell/Preview.swift -o bin/SkinPreview
bin/SkinPreview
