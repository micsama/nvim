#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
out=build/profile-joint
mkdir -p "$out"
xcrun clang -O3 -Wall -c ime/engine/Warm.c -o "$out/Warm.o"
xcrun clang -O3 -Wall -c ime/engine/Transducer.c -o "$out/Joint.o"
flags=(-D JOINT_PROFILE)
binary="$out/Profile"
case "${2:-}" in
  --trace) flags=() ;;
  --stages) binary="$out/Stages" ;;
esac
xcrun swiftc -O "${flags[@]}" -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" \
  -import-objc-header ime/engine/Decode.h -framework Accelerate \
  ime/engine/*.swift debug/Profile.swift "$out"/{Warm,Joint}.o -o "$binary"
"$binary" "${1:-$HOME/Library/Input Methods/Xiaohe.app/Contents/Resources}" "${@:2}"
