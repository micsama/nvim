#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build/{schema,compiled,lib}
if [[ -z "${PYTHON:-}" ]] && ! python3 -c "import pypinyin" 2>/dev/null && [[ -x "$HOME/.venvs/base/bin/python3" ]]; then PYTHON="$HOME/.venvs/base/bin/python3"; fi
cp -L vendor/dist/lib/librime.1.dylib build/lib/
codesign --force --sign - build/lib/librime.1.dylib
cp app/default.yaml build/schema/
awk -F '\t' 'BEGIN{OFS="\t"} $1=="嗯" && $2=="en" {$3=200000} {print}' vendor/pinyin_simp.dict.yaml > build/schema/pinyin_simp.dict.yaml
"${PYTHON:-python3}" app/lexicon.py > build/terms.log
cat app/extra.tsv build/extensions.tsv build/singles.tsv >> build/schema/pinyin_simp.dict.yaml
if [[ "${BASIC_ONLY:-0}" != 1 ]]; then
  cat build/four.tsv >> build/schema/pinyin_simp.dict.yaml
fi
# Use the upstream Flypy spelling rules only, with no reverse lookup, auxiliary keys or initials.
cat app/flylab.schema.yaml > build/schema/flylab.schema.yaml
sed -n '/^  algebra:/,/^translator:/{ /^  algebra:/d; /^translator:/!p; }' vendor/flypy.yaml >> build/schema/flylab.schema.yaml
xcrun clang -O2 -Wall -Ivendor/dist/include -c app/Bridge.c -o build/Bridge.o
xcrun clang app/Deploy.c build/Bridge.o -Lbuild/lib -lrime.1 -Wl,-rpath,@executable_path/lib -o build/Deploy
build/Deploy "$PWD/build/schema" "$PWD/build/compiled"
test -s build/compiled/build/flylab.prism.bin
cp build/topics.json build/terms.json build/readings.json build/compiled/
xcrun clang -O3 -Wall -c app/Encoder.c -o build/Encoder.o
if [[ -f models/semantic/model.safetensors && -f models/semantic/tokenizer.json ]]; then
  "${PYTHON:-python3}" app/pack-model.py
  cp build/{encoder.bin,tokens.json} build/compiled/
fi

if [[ -f models/social/syllables.bin && -f models/social/syllables.json ]]; then
  cp models/social/syllables.{bin,json} build/compiled/
fi
