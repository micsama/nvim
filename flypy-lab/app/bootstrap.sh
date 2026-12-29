#!/bin/bash
# Explicit build-time fetch only. Runtime never invokes this script.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p vendor
cd vendor
fetch() {
  local name="$1" hash="$2" url="$3"
  if [[ ! -f "$name" ]]; then
    curl --fail --location --silent --show-error --max-time 150 --retry 2 "$url" -o "$name.part"
    echo "$hash  $name.part" | shasum -a 256 -c -
    mv "$name.part" "$name"
  fi
  echo "$hash  $name" | shasum -a 256 -c -
}
fetch rime.tar.bz2 cf6ab85ebf5b4ac63db1ca227520e4d7c3a149601691f42d8cfa2872da956154 https://github.com/rime/librime/releases/download/1.19.0/rime-1.19.0-macOS-universal.tar.bz2
fetch pinyin_simp.dict.yaml e341598343a0f0f2035bb1aafc34a7f3bb7887deeecb3f60796262aaa2983e6b https://raw.githubusercontent.com/rime/rime-pinyin-simp/master/pinyin_simp.dict.yaml
fetch zdic_cybs.txt fc38bd44251a1f219dcb8533f24784e96dd7c803b91f70772e2d4052253bdbbe https://raw.githubusercontent.com/mozillazg/phrase-pinyin-data/master/zdic_cybs.txt
fetch phrases-LICENSE 89ac55df747e4776088c3e77531ef61b973a1a59dd8e6a4548a58996da9a4f70 https://raw.githubusercontent.com/mozillazg/phrase-pinyin-data/master/LICENSE
fetch flypy.yaml 6b522a7e9cb743474287a14678597460bd124369f32573dd63e8f04e7c41d4b9 https://raw.githubusercontent.com/rime/rime-double-pinyin/master/double_pinyin_flypy.schema.yaml
fetch dict-LICENSE cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30 https://raw.githubusercontent.com/rime/rime-pinyin-simp/master/LICENSE
fetch librime-LICENSE f67d27a6d2d586fcfed4b4c886a83747095396a39b6641e18e855086be2ec400 https://raw.githubusercontent.com/rime/librime/1.19.0/LICENSE
tar -xjf rime.tar.bz2 dist/include dist/lib/librime.1.19.0.dylib dist/lib/librime.1.dylib dist/lib/librime.dylib
