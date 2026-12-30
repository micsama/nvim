#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
target="$HOME/Library/Input Methods/Xiaohe.app"
switched=""
codesign --verify --deep --strict FlyCursor.app
mkdir -p "$HOME/Library/Input Methods"
if [[ -e "$target" ]]; then
  [[ "$(plutil -extract CFBundleIdentifier raw "$target/Contents/Info.plist")" == local.inputmethod.Xiaohe ]] || exit 2
  if diff -qr "$target/Contents" FlyCursor.app/Contents >/dev/null; then
    if ./Register >/dev/null; then
      echo "当前版本已经安装并启用。"
      exit 0
    fi
  else
    mkdir -p "$HOME/Library/Application Support/FlypyLab"
    previous=$(mktemp -d "$HOME/Library/Application Support/FlypyLab/previous.XXXXXX")
    ditto FlyCursor.app "$previous/new.app"
    codesign --verify --strict --deep "$previous/new.app"
    switched=$(./Register --switch-for-update)
    if [[ "$switched" == switched ]]; then trap './Register --resume' EXIT; fi
    ./Register --quit-for-update
    mv "$target" "$previous/old.bundle"
    if ! mv "$previous/new.app" "$target"; then mv "$previous/old.bundle" "$target"; exit 1; fi
    rm -rf "$previous/old.bundle"
    rmdir "$previous"
    echo "已更新小鹤前文。"
  fi
else
  ditto FlyCursor.app "$target"
fi
codesign --verify --deep --strict "$target"
if ./Register --enable; then
  # macOS may publish the child mode before the parent is enabled.
  for attempt in {1..30}; do
    if ./Register; then
      if [[ "$switched" == switched ]]; then
        trap - EXIT
        ./Register --resume
      else
        echo "已启用，保留当前输入源。"
      fi
      exit 0
    fi
    sleep 0.5
  done
fi
./Register --diagnose || true
echo "已安装。请在系统设置的「键盘 → 文字输入 → 编辑」中添加「小鹤前文」。"
exit 1
