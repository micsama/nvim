#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="build/小鹤语料箱.app/Contents"
mkdir -p "$out/MacOS" "$out/Resources"
mkdir -pm 700 private/投放
cp build/FlyCursor.app/Contents/Resources/FlypyLab.tiff "$out/Resources/"
cat > "$out/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleName</key><string>小鹤语料箱</string>
<key>CFBundleExecutable</key><string>Inbox</string>
<key>CFBundleIconFile</key><string>FlypyLab.tiff</string>
<key>CFBundleIdentifier</key><string>local.flytype.Inbox</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>NSPrincipalClass</key><string>NSApplication</string>
</dict></plist>
EOF
xcrun swiftc -parse-as-library -O -module-cache-path "${TMPDIR:-/tmp}/flytype-swift-cache" training/corpus/Inbox.swift -o "$out/MacOS/Inbox"
codesign --force --sign - build/小鹤语料箱.app
codesign --verify --deep --strict build/小鹤语料箱.app
