#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=build/profile-joint
mkdir -p "$out"
xcrun clang -O3 -Wall -c cursor/Decode.c -o "$out/Decode.o"
xcrun clang -O3 -Wall -c cursor/Transducer.c -o "$out/Joint.o"
xcrun swiftc -O -D JOINT_PROFILE -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" \
  -import-objc-header cursor/Decode.h -framework Accelerate \
  cursor/{Transducer,CursorEngine,Feedback,PersonalLexicon,Timing,Profile}.swift \
  app/{Composition,Event,Symbols}.swift "$out"/{Decode,Joint}.o -o "$out/Profile"
"$out/Profile" "${1:-$HOME/Library/Input Methods/Xiaohe.app/Contents/Resources}"
