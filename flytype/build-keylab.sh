#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python="${KEYLAB_PYTHON:-python3}"
dest="$PWD/build/小鹤逐轮试打.app/Contents"
mkdir -p "$dest/MacOS"
"$python" - "$dest" <<'PY'
import os, sys, plistlib
from pathlib import Path
import torch, safetensors.torch
config = dict(CFBundleIdentifier='local.flytype.KeyLab', CFBundleName='小鹤逐轮试打',
              CFBundleExecutable='KeyLab', CFBundlePackageType='APPL', CFBundleVersion='1',
              LabRoot=str(Path.cwd()), LabPython=sys.executable, LabModules=os.getenv('PYTHONPATH', ''))
(Path(sys.argv[1])/'Info.plist').write_bytes(plistlib.dumps(config))
PY
xcrun swiftc -parse-as-library -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" app/KeyLab.swift -o "$dest/MacOS/KeyLab"
codesign -f -s - "$dest/.."
codesign --verify --strict "$dest/.."
