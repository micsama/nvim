#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
usage() {
  echo "Usage: bash scripts/build.sh [--check | --w2 | --w2-trial | --prefix-trial | --word-trial | --transfer-trial | --phrase-trial | --int4-trial]" >&2
  exit 2
}
[[ $# -le 1 ]] || usage
cp ime/assets/{readings.json,pypinyin-LICENSE} build/
xcrun clang -fobjc-arc -O2 -Wall ime/app/Register.m -framework Carbon -framework Cocoa -o build/Register
cp ime/app/安装小鹤.command build/
stage=$(mktemp -d "$PWD/build/.cursor.XXXXXX")
trap 'rm -rf "$stage"' EXIT
out="$stage/小鹤前文试打.app/Contents"
mkdir -p "$out"/{MacOS,Resources/Licenses}
model=${FLYTYPE_MODEL:-transduce-phrases-lccc-qat}
bits=${FLYTYPE_BITS:-4}
trial=""
case "${1:-}" in
  ""|--check) ;;
  --prefix-trial)
    export FLYTYPE_RUN=${FLYTYPE_RUN:-w2}
    model=${FLYTYPE_MODEL:-transduce-phrases-w2-cuda-qat}
    trial="小鹤前缀试打"
    ident=PathPrefixTrial ;;
  --w2|--w2-trial)
    export FLYTYPE_RUN=w2
    model=transduce-phrases-w2-cuda-qat
    bits=4
    if [[ "$1" == --w2-trial ]]; then
      trial="小鹤 W2 试打"
      ident=W2Trial
    else
      set -- --check
    fi ;;
  --word-trial|--transfer-trial)
    model=transduce-phrases-context-joint-qat
    bits=4
    if [[ "$1" == --word-trial ]]; then
      trial="小鹤 W2 整词试打"
      ident=W2WordTrial
      export FLYTYPE_RUN=w2-word-trial
    else
      trial="小鹤 W2 迁移试打"
      ident=W2TransferTrial
      export FLYTYPE_RUN=w2-switch-transfer
    fi ;;
  --phrase-trial)
    trial="小鹤词表试打"
    ident=PhraseTrial
    model=transduce-phrases-lccc
    bits=32 ;;
  --int4-trial)
    trial="小鹤 INT4 试打"
    ident=Int4Trial
    bits=4 ;;
  *) usage ;;
esac
args=("$out/Resources" --model "$model" --bits "$bits")
case "${1:-}" in
  --w2-trial|--word-trial|--transfer-trial)
    parts=private/identifier-parts/counts.json
    if [[ ! -f "$parts" ]]; then .venv/bin/python -m training.corpus.tech identifiers; fi
    args+=(--english-parts "$parts") ;;
esac
case "${1:-}" in
  --prefix-trial) args+=(--path-prefix) ;;
  --word-trial|--transfer-trial) args+=(--word-reader --path-prefix) ;;
esac
.venv/bin/python -m training.model.export_transducer "${args[@]}"
cp data/catalog.tsv data/books.tsv "$out/Resources/Licenses/"
cp data/corpus/sources/{THUOCL/THUOCL-LICENSE,jieba/jieba-LICENSE} "$out/Resources/Licenses/"
cp build/readings.json "$out/Resources/"
cp build/pypinyin-LICENSE ime/assets/{LCCC-LICENSE,dict-LICENSE} data/sources.tsv data/contributors.txt ime/app/NOTICE.txt "$out/Resources/Licenses/"
python3 - "$out" <<'PY'
import plistlib,sys
from pathlib import Path
pl = dict(CFBundleExecutable='FlyCursor', CFBundleIdentifier='local.flypylab.CursorTrial',
    CFBundleName='小鹤前文试打',CFBundleDisplayName='小鹤前文试打',CFBundleVersion='13',
    CFBundleShortVersionString='0.3.0',CFBundlePackageType='APPL',NSHighResolutionCapable=True)
(Path(sys.argv[1])/'Info.plist').write_bytes(plistlib.dumps(pl))
PY
flags=(-O -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" -import-objc-header ime/engine/Decode.h -framework Accelerate)
if [[ -n "$trial" ]]; then
  flags+=(-D PHRASE_TRIAL)
  plutil -replace CFBundleIdentifier -string "local.flypylab.$ident" "$out/Info.plist"
  for field in CFBundleName CFBundleDisplayName; do
    plutil -replace "$field" -string "$trial" "$out/Info.plist"
  done
fi
xcrun clang -O3 -Wall -c ime/engine/Warm.c -o build/Warm.o
xcrun clang -O3 -Wall -c ime/engine/Transducer.c -o build/Joint.o
common=(ime/engine/*.swift build/Warm.o build/Joint.o)
ui=(ime/app/{Theme,Look,Motion,Charm,Settings,Panel,Drawing}.swift)
build_and_check_replay() {
  xcrun swiftc "${flags[@]}" -D SEARCH_TRACE "${common[@]}" debug/Check.swift -o build/CursorCheck
  xcrun swiftc "${flags[@]}" "${common[@]}" debug/Effort.swift -o build/Effort
  build/CursorCheck "$1" < /dev/null
}
xcrun swiftc "${flags[@]}" "${common[@]}" "${ui[@]}" debug/{Preview,Trial}.swift -o "$out/MacOS/FlyCursor"
codesign --force --sign - "$stage/小鹤前文试打.app"
codesign --verify --strict --deep "$stage/小鹤前文试打.app"
if [[ -n "$trial" ]]; then
  if [[ "$1" == --word-trial || "$1" == --transfer-trial ]]; then build_and_check_replay "$out/Resources"; fi
  dest="build/$trial.app"
  if [[ -d "$dest" ]]; then mv "$dest" "$stage/previous"; fi
  mv "$stage/小鹤前文试打.app" "$dest"
  exit 0
fi
server="$stage/FlyCursor.app/Contents"
mkdir -p "$server/MacOS"
cp -R "$out/Resources" "$server/"
python3 - "$server" <<'PY'
import plistlib,sys
from pathlib import Path
pl = plistlib.loads(Path('ime/app/Info.plist').read_bytes())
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
xcrun swiftc -O -parse-as-library -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" ime/app/Icon.swift -o build/CursorIcon
build/CursorIcon "$server/Resources/FlypyLab.tiff"
xcrun swiftc "${flags[@]}" "${common[@]}" "${ui[@]}" ime/app/{Controller,Server}.swift -o "$server/MacOS/FlyCursor"
codesign --force --sign - "$stage/FlyCursor.app"
codesign --verify --strict --deep "$stage/FlyCursor.app"
if [[ "${1:-}" == "--check" ]]; then
  [[ "$(plutil -extract TICapsLockLanguageSwitchCapable raw "$server/Info.plist")" == true ]]
  [[ "$(plutil -extract ComponentInputModeDict.tsVisibleInputModeOrderedArrayKey.0 raw "$server/Info.plist")" == local.inputmethod.Xiaohe.Shuangpin ]]
  build_and_check_replay "$server/Resources"
fi
if [[ -d build/FlyCursor.app ]]; then mv build/FlyCursor.app "$stage/previous-ime"; fi
mv "$stage/FlyCursor.app" build/
dest=build/小鹤前文试打.app
if [[ -d "$dest" ]]; then mv "$dest" "$stage/previous"; fi
mv "$stage/小鹤前文试打.app" "$dest"
