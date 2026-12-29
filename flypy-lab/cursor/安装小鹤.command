#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
target="$HOME/Library/Input Methods/FlyCursor.app"
codesign --verify --deep --strict FlyCursor.app
mkdir -p "$HOME/Library/Input Methods"
if [[ -e "$target" ]]; then
  [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$target/Contents/Info.plist")" == local.inputmethod.FlyCursor ]] || exit 2
  if cmp -s "$target/Contents/Info.plist" FlyCursor.app/Contents/Info.plist &&
     cmp -s "$target/Contents/MacOS/FlyCursor" FlyCursor.app/Contents/MacOS/FlyCursor &&
     cmp -s "$target/Contents/Resources/syllables.bin" FlyCursor.app/Contents/Resources/syllables.bin; then
    echo "当前版本已经安装。"
  else
    mkdir -p "$HOME/Library/Application Support/FlypyLab"
    previous=$(mktemp -d "$HOME/Library/Application Support/FlypyLab/previous.XXXXXX")
    ditto FlyCursor.app "$previous/new.app"
    codesign --verify --strict --deep "$previous/new.app"
    mv "$target" "$previous/old.bundle"
    if ! mv "$previous/new.app" "$target"; then mv "$previous/old.bundle" "$target"; exit 1; fi
    echo "已更新。仍在使用的进程将在下次启动时加载新版，旧版保留在 ${previous}。"
  fi
else
  ditto FlyCursor.app "$target"
fi
codesign --verify --deep --strict "$target"
if ./Register --enable; then
  echo "已启用。在输入法菜单里选择「小鹤前文」。"
else
  echo "已安装。如果输入法菜单中没有「小鹤前文」，请在系统设置的「键盘 → 文本输入 → 编辑」中添加。"
  exit 1
fi
