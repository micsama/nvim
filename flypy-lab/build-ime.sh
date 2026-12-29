#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
./app/prepare-rime.sh
# Build both bundles away from running applications. Never mutate an in-use mapped model.
stage=$(mktemp -d "$PWD/build/.release.XXXXXX")
out="$stage/FlypyLab.app/Contents"
mkdir -p "$out"/{MacOS,Frameworks,Resources/Rime/build,Resources/Licenses}
cp app/Info.plist "$out/Info.plist"
plutil -lint "$out/Info.plist"
cp build/lib/librime.1.dylib "$out/Frameworks/"
cp build/compiled/build/* "$out/Resources/Rime/build/"
cp build/topics.json build/terms.json build/readings.json "$out/Resources/Rime/"
cp build/pypinyin-LICENSE vendor/{phrases,dict,librime}-LICENSE "$out/Resources/Licenses/"
if [[ -f models/semantic/model.safetensors && -f models/semantic/tokenizer.json ]]; then
  cp build/{encoder.bin,tokens.json} "$out/Resources/Rime/"
  cp models/semantic/LICENSE.APACHE "$out/Resources/Licenses/BypBERT-LICENSE"
fi
if [[ -f models/social/syllables.bin && -f models/social/syllables.json ]]; then
  cp models/social/syllables.{bin,json} "$out/Resources/Rime/"
  cp models/social/{contributors.txt,sources.tsv,LCCC-LICENSE} "$out/Resources/Licenses/"
fi
cp app/NOTICE.txt "$out/Resources/Licenses/"
flags=(-O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache")
xcrun swiftc "${flags[@]}" -parse-as-library app/Icon.swift -o build/Icon
build/Icon "$out/Resources/FlypyLab.tiff"
xcrun swiftc "${flags[@]}" -import-objc-header app/Bridge.h app/{Controller,ContextScorer,Preferences,Composition,FlyEngine,Event,Theme,Panel,Main,Preview}.swift shell/{Engine,Strip}.swift build/Bridge.o build/Encoder.o -framework Accelerate -Lbuild/lib -lrime.1 -Xlinker -rpath -Xlinker @executable_path/../Frameworks -o "$out/MacOS/FlypyLab"
codesign --force --sign - "$out/Frameworks/librime.1.dylib"
codesign --force --sign - "$stage/FlypyLab.app"
codesign --verify --strict --deep "$stage/FlypyLab.app"
# Standalone test application without any IMK registration keys.
trial="$stage/小鹤试打.app/Contents"
mkdir -p "$trial"/{MacOS,Frameworks,Resources}
cp "$out/MacOS/FlypyLab" "$trial/MacOS/"
cp "$out/Frameworks/librime.1.dylib" "$trial/Frameworks/"
cp -R "$out/Resources/" "$trial/Resources/"
python3 - "$trial" <<'PY'
from pathlib import Path
import plistlib, sys
plist=plistlib.loads(Path('app/Info.plist').read_bytes())
plist={k:v for k,v in plist.items() if not k.startswith(('InputMethod','TIS','tsInput','LSUI'))}
plist.update(CFBundleIdentifier='local.flypylab.Trial', CFBundleName='小鹤试打', CFBundleDisplayName='小鹤试打')
(Path(sys.argv[1]) / 'Info.plist').write_bytes(plistlib.dumps(plist))
PY
codesign --force --sign - "$stage/小鹤试打.app"
codesign --verify --strict --deep "$stage/小鹤试打.app"

for name in FlypyLab 小鹤试打; do
  dest="build/$name.app"
  if [[ -d "$dest" ]]; then mv "$dest" "$stage/$name.previous"; fi
  mv "$stage/$name.app" "$dest"
done
