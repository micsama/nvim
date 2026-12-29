#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p bin
if [[ ! -x bin/Rank || src/Rank.swift -nt bin/Rank ]]; then
  xcrun swiftc -O -Xcc -DACCELERATE_NEW_LAPACK -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" src/Rank.swift -o bin/Rank
fi
exec bin/Rank "$@"
