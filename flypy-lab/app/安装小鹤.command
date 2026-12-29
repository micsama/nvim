#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
target="$HOME/Library/Input Methods/Xiaohe.app"
codesign --verify --deep --strict FlyCursor.app
mkdir -p "$HOME/Library/Input Methods"
if [[ -e "$target" ]]; then
  [[ "$(plutil -extract CFBundleIdentifier raw "$target/Contents/Info.plist")" == local.inputmethod.Xiaohe ]] || exit 2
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
  # macOS may publish the child mode before the parent is enabled.
  for attempt in {1..30}; do
    if ./Register; then
      echo "已启用。在输入法菜单里选择「小鹤前文」。"
      exit 0
    fi
    sleep 0.5
  done
fi
./Register --diagnose || true
echo "已安装。请在系统设置的「键盘 → 文字输入 → 编辑」中添加「小鹤前文」。"
exit 1
