#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
base=build/小鹤前文试打.app
destApp=build/小鹤混输试打.app
[[ -d "$base" ]] || bash build-cursor.sh
stage=$(mktemp -d "${TMPDIR:-/tmp}/mixed.XXXXXX")
app="$stage/小鹤混输试打.app"
out="$app/Contents"
mkdir -p "$out"/{Resources,MacOS}
cp "$base/Contents/Info.plist" "$out/"
plutil -replace CFBundleIdentifier -string local.flypylab.MixedTrial "$out/Info.plist"
plutil -replace CFBundleName -string 小鹤混输试打 "$out/Info.plist"
plutil -replace CFBundleDisplayName -string 小鹤混输试打 "$out/Info.plist"
cp -R "$base/Contents/Resources/Licenses" "$out/Resources/"
cp cursor/assets/readings.json "$out/Resources/"
python3 ../flytype/general/export.py --cursor --checkpoint ../flytype/private/cursor-balanced --out "$out/Resources"
python3 ../flytype/general/export.py --checkpoint ../flytype/private/script-technical --out "$out/Resources"
for model in gated balanced-large; do
  dest="$out/Resources/$model"
  if [[ "$model" == gated ]]; then
    ../flytype/.venv/bin/python ../flytype/general/export.py --cursor --checkpoint ../flytype/private/cursor-balanced --lattice ../flytype/private/lattice-gated --out "$dest"
  else
    python3 ../flytype/general/export.py --cursor --checkpoint "../flytype/private/cursor-$model" --out "$dest"
  fi
  cp cursor/assets/readings.json "$dest/"
done
xcrun clang -O3 -Wall -c cursor/Decode.c -o build/Mixed.o
xcrun swiftc -D MIXED -O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" -import-objc-header cursor/Decode.h -framework Accelerate cursor/{Model,CursorEngine,Feedback,Timing,Script}.swift app/{Composition,Event,Symbols,Theme,Preview,Panel,Drawing,Trial}.swift build/Mixed.o -o "$out/MacOS/FlyCursor"
codesign --force --sign - "$app"
codesign --verify --strict --deep "$app"
if [[ -d "$destApp" ]]; then mv "$destApp" "$stage/previous.app"; fi
mv "$app" "$destApp"
