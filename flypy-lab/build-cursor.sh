#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
checkpoint=$(cd "${CHECKPOINT:-../flytype/checkpoints/cursor-v2}" && pwd)
python3 ../flytype/general/export.py --cursor --checkpoint "$checkpoint"
cp cursor/assets/{readings.json,pypinyin-LICENSE} build/
xcrun clang -fobjc-arc -O2 -Wall app/Register.m -framework Carbon -framework Cocoa -o build/Register
cp app/安装小鹤.command build/
stage=$(mktemp -d "$PWD/build/.cursor.XXXXXX")
out="$stage/小鹤前文试打.app/Contents"
mkdir -p "$out"/{MacOS,Resources/Licenses}
cp build/readings.json models/cursor/syllables.{json,bin} "$out/Resources/"
cp build/pypinyin-LICENSE cursor/assets/{LCCC-LICENSE,dict-LICENSE} ../flytype/data/sources.tsv ../flytype/general/contributors.txt app/NOTICE.txt "$out/Resources/Licenses/"
python3 - "$out" <<'PY'
import plistlib,sys
from pathlib import Path
pl = dict(CFBundleExecutable='FlyCursor', CFBundleIdentifier='local.flypylab.CursorTrial',
    CFBundleName='小鹤前文试打',CFBundleDisplayName='小鹤前文试打',CFBundleVersion='6',
    CFBundleShortVersionString='0.2.6',CFBundlePackageType='APPL',NSHighResolutionCapable=True)
(Path(sys.argv[1])/'Info.plist').write_bytes(plistlib.dumps(pl))
PY
flags=(-O -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" -import-objc-header cursor/Decode.h -framework Accelerate)
xcrun clang -O3 -Wall -c cursor/Decode.c -o build/Cursor.o
common=(cursor/{Model,CursorEngine,Feedback,Timing}.swift app/{Composition,Event,Symbols}.swift build/Cursor.o)
xcrun swiftc "${flags[@]}" "${common[@]}" app/{Theme,Preview,Panel}.swift app/Drawing.swift app/Trial.swift -o "$out/MacOS/FlyCursor"
codesign --force --sign - "$stage/小鹤前文试打.app"
codesign --verify --strict --deep "$stage/小鹤前文试打.app"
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
          InputMethodConnectionName=identifier+"_Connection",CFBundleVersion="6",CFBundleShortVersionString="0.2.6",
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
    (loc/"InfoPlist.strings").write_text(f'"{mode}" = "小鹤前文";\n', encoding="utf-8")
PY
xcrun swiftc -O -parse-as-library -module-cache-path "${TMPDIR:-/tmp}/flypy-lab-swift-cache" app/Icon.swift -o build/CursorIcon
build/CursorIcon "$server/Resources/FlypyLab.tiff"
xcrun swiftc "${flags[@]}" "${common[@]}" app/{Controller,Theme,Panel}.swift app/Drawing.swift app/Server.swift -o "$server/MacOS/FlyCursor"
codesign --force --sign - "$stage/FlyCursor.app"
codesign --verify --strict --deep "$stage/FlyCursor.app"
if [[ -d build/FlyCursor.app ]]; then mv build/FlyCursor.app "$stage/previous-ime"; fi
mv "$stage/FlyCursor.app" build/
dest=build/小鹤前文试打.app
if [[ -d "$dest" ]]; then mv "$dest" "$stage/previous"; fi
mv "$stage/小鹤前文试打.app" "$dest"
if [[ "${1:-}" == "--check" ]]; then
  [[ "$(plutil -extract TICapsLockLanguageSwitchCapable raw build/FlyCursor.app/Contents/Info.plist)" == true ]]
  [[ "$(plutil -extract ComponentInputModeDict.tsVisibleInputModeOrderedArrayKey.0 raw build/FlyCursor.app/Contents/Info.plist)" == local.inputmethod.Xiaohe.Shuangpin ]]
  xcrun swiftc "${flags[@]}" "${common[@]}" cursor/Check.swift -o build/CursorCheck
  result=results/cursor-native.txt
  if [[ "${checkpoint##*/}" != cursor-v2 ]]; then
    result=build/variant-check.txt
  fi
  if [[ -x ../flytype/.venv/bin/python && -f ../flytype/data/corpus/lccc/test.tsv ]]; then
    (cd ../flytype && .venv/bin/python -m general.eval_cursor --replay "$checkpoint") | build/CursorCheck "$dest/Contents/Resources" | tee "$result"
  else
    build/CursorCheck "$dest/Contents/Resources" < /dev/null
  fi
fi
