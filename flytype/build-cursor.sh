#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != "--check" && "$1" != "--phrase-trial" && "$1" != "--int4-trial" ) ]]; then
  echo "Usage: bash build-cursor.sh [--check | --phrase-trial | --int4-trial]" >&2
  exit 2
fi
cp cursor/assets/{readings.json,pypinyin-LICENSE} build/
xcrun clang -fobjc-arc -O2 -Wall app/Register.m -framework Carbon -framework Cocoa -o build/Register
cp app/安装小鹤.command build/
stage=$(mktemp -d "$PWD/build/.cursor.XXXXXX")
out="$stage/小鹤前文试打.app/Contents"
mkdir -p "$out"/{MacOS,Resources/Licenses}
model=${FLYTYPE_MODEL:-transduce-adapt}
bits=${FLYTYPE_BITS:-32}
trial=""
case "${1:-}" in
  --phrase-trial)
    trial="小鹤词表试打"
    ident=PhraseTrial
    model=transduce-phrases-lccc
    bits=32 ;;
  --int4-trial)
    trial="小鹤 INT4 试打"
    ident=Int4Trial
    model=${FLYTYPE_MODEL:-transduce-phrases-lccc-qat}
    bits=4 ;;
esac
.venv/bin/python -m general.export_transducer "$out/Resources" --model "$model" --bits "$bits"
cp data/catalog.tsv data/books.tsv "$out/Resources/Licenses/"
cp data/corpus/sources/{THUOCL/THUOCL-LICENSE,jieba/jieba-LICENSE} "$out/Resources/Licenses/"
cp build/readings.json "$out/Resources/"
cp build/pypinyin-LICENSE cursor/assets/{LCCC-LICENSE,dict-LICENSE} data/sources.tsv general/contributors.txt app/NOTICE.txt "$out/Resources/Licenses/"
python3 - "$out" <<'PY'
import plistlib,sys
from pathlib import Path
pl = dict(CFBundleExecutable='FlyCursor', CFBundleIdentifier='local.flypylab.CursorTrial',
    CFBundleName='小鹤前文试打',CFBundleDisplayName='小鹤前文试打',CFBundleVersion='13',
    CFBundleShortVersionString='0.3.0',CFBundlePackageType='APPL',NSHighResolutionCapable=True)
(Path(sys.argv[1])/'Info.plist').write_bytes(plistlib.dumps(pl))
PY
flags=(-O -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" -import-objc-header cursor/Decode.h -framework Accelerate)
if [[ -n "$trial" ]]; then
  flags+=(-D PHRASE_TRIAL)
  plutil -replace CFBundleIdentifier -string "local.flypylab.$ident" "$out/Info.plist"
  for field in CFBundleName CFBundleDisplayName; do
    plutil -replace "$field" -string "$trial" "$out/Info.plist"
  done
fi
xcrun clang -O3 -Wall -c cursor/Decode.c -o build/Cursor.o
xcrun clang -O3 -Wall -c cursor/Transducer.c -o build/Joint.o
common=(cursor/{Transducer,CursorEngine,Feedback,PersonalLexicon,Timing}.swift app/{Composition,Event,Symbols}.swift build/Cursor.o build/Joint.o)
xcrun swiftc "${flags[@]}" "${common[@]}" app/{Theme,Look,Settings,Preview,Panel}.swift app/Drawing.swift app/Trial.swift -o "$out/MacOS/FlyCursor"
codesign --force --sign - "$stage/小鹤前文试打.app"
codesign --verify --strict --deep "$stage/小鹤前文试打.app"
if [[ -n "$trial" ]]; then
  dest="build/$trial.app"
  if [[ -d "$dest" ]]; then mv "$dest" "$stage/previous"; fi
  mv "$stage/小鹤前文试打.app" "$dest"
  rm -rf "$stage/previous"
  rmdir "$stage"
  exit 0
fi
server="$stage/FlyCursor.app/Contents"
mkdir -p "$server/MacOS"
cp -R "$out/Resources" "$server/"
python3 - "$server" <<'PY'
import plistlib,sys
from pathlib import Path
pl = plistlib.loads(Path('app/Info.plist').read_bytes())
identifier = "local.inputmethod.Xiaohe"
pl.update(CFBundleExecutable="FlyCursor", CFBundleIdentifier=identifier, TISInputSourceID=identifier,
          TICapsLockLanguageSwitchCapable=True,
          InputMethodConnectionName=identifier+"_Connection",CFBundleVersion="13",CFBundleShortVersionString="0.3.0",
          CFBundleName="小鹤",CFBundleDisplayName="小鹤")
# Register one selectable Chinese mode. macOS owns the Latin input source.
mode = identifier + ".Shuangpin"
pl["ComponentInputModeDict"] = dict(
    tsVisibleInputModeOrderedArrayKey=[mode],
    tsInputModeListKey={mode: dict(
        TISInputSourceID=mode, TISIntendedLanguage="zh-Hans",
        tsInputModeIsVisibleKey=True, tsInputModeDefaultStateKey=True,
        tsInputModePrimaryInScriptKey=True, tsInputModeScriptKey="smSimpChinese",
        tsInputModeMenuIconFileKey=pl["tsInputMethodIconFileKey"],
        tsInputModePaletteIconFileKey=pl["tsInputMethodIconFileKey"])})
root = Path(sys.argv[1])
(root/"Info.plist").write_bytes(plistlib.dumps(pl))
for language in ("zh-Hans", "en"):
    loc = root/"Resources"/(language + ".lproj")
    loc.mkdir()
    (loc/"InfoPlist.strings").write_text(
        f'"{mode}" = "小鹤前文";\nCFBundleName = "小鹤";\nCFBundleDisplayName = "小鹤";\n', encoding="utf-8")
PY
xcrun swiftc -O -parse-as-library -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" app/Icon.swift -o build/CursorIcon
build/CursorIcon "$server/Resources/FlypyLab.tiff"
xcrun swiftc "${flags[@]}" "${common[@]}" app/{Controller,Theme,Look,Settings,Panel}.swift app/Drawing.swift app/Server.swift -o "$server/MacOS/FlyCursor"
codesign --force --sign - "$stage/FlyCursor.app"
codesign --verify --strict --deep "$stage/FlyCursor.app"
if [[ "${1:-}" == "--check" ]]; then
  [[ "$(plutil -extract TICapsLockLanguageSwitchCapable raw "$server/Info.plist")" == true ]]
  [[ "$(plutil -extract ComponentInputModeDict.tsVisibleInputModeOrderedArrayKey.0 raw "$server/Info.plist")" == local.inputmethod.Xiaohe.Shuangpin ]]
  xcrun swiftc "${flags[@]}" "${common[@]}" cursor/Check.swift -o build/CursorCheck
  build/CursorCheck "$server/Resources" < /dev/null
fi
if [[ -d build/FlyCursor.app ]]; then mv build/FlyCursor.app "$stage/previous-ime"; fi
mv "$stage/FlyCursor.app" build/
dest=build/小鹤前文试打.app
if [[ -d "$dest" ]]; then mv "$dest" "$stage/previous"; fi
mv "$stage/小鹤前文试打.app" "$dest"
rm -rf "$stage/previous-ime" "$stage/previous"
rmdir "$stage"
