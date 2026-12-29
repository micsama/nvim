"""Build pronunciation data, topic hints and optional corpus-based completions offline."""

from collections import defaultdict
from importlib.metadata import distribution
from pathlib import Path
import json
from math import prod
import re
import sys

from pypinyin import lazy_pinyin
from pypinyin.constants import PINYIN_DICT
from pypinyin.contrib.tone_convert import to_normal

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from prepare import encode

source = (
    (root / "vendor/pinyin_simp.dict.yaml").read_text()
    + "\n"
    + (root / "app/extra.tsv").read_text()
)
seen = set()
popular = defaultdict(list)
counts = defaultdict(int)

for line in source.splitlines():
    fields = line.split("\t")
    if len(fields) != 3 or not fields[2].isdigit():
        continue
    word, phon, count = fields
    seen.add((word, phon))
    if len(word) == 1:
        counts[word] += int(count)
    if not 2 <= len(word) <= 4:
        continue
    try:
        key = "".join(encode(p) for p in phon.split())
    except (ValueError, IndexError):
        continue
    if len(key) != 2 * len(word):
        continue
    if int(count) >= 2000:
        popular[key].append(word)

out = defaultdict(list)
domains = {}
group = None
with (root / "build/extensions.tsv").open("w") as target:
    for line in (root / "app/terms.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            group = line[1:-1]
            continue
        word, _, override = line.partition("\t")
        if word.isascii():
            # The spelling itself is the key. An app name cannot silently replace a command.
            assert not override and word.isalnum()
            word = word.lower()
            code = word
        else:
            assert re.fullmatch("[一-鿿]+", word)
            py = lazy_pinyin(word)
            if word in ("重排", "重构"):
                py[0] = "chong"
            phon = " ".join(py)
            code = override or "".join(encode(p) for p in py)
            if (word, phon) not in seen:
                seen.add((word, phon))
                print(word, phon, 1500, sep="\t", file=target)
        assert group and re.fullmatch("[a-z0-9]+", code)
        out[code].append(word)
        domains[word] = group
        print(group, word, code)

common = {
    k: [w for w in popular[k] if w not in words]
    for k, words in out.items()
    if k in popular
}
(root / "build/terms.json").write_text(json.dumps(out, ensure_ascii=False))
(root / "build/topics.json").write_text(
    json.dumps(
        dict(domain=domains, common=common,
             pairs=sorted({word for word, _ in seen if len(word) == 2})),
        ensure_ascii=False,
    )
)


# Supplement sparse four-character coverage at build time. The read-only
# pronunciation data supplies no usage counts, so keep the lowest positive weight.
existing = {word for word, _ in seen}
readings = (root / "vendor/zdic_cybs.txt").read_text().splitlines()
groups = defaultdict(list)
for line in readings:
    word, _, reading = line.partition(": ")
    if word in existing or not re.fullmatch("[一-鿿]{4}", word):
        continue
    py = [to_normal(p) for p in reading.split()]
    if len(py) != 4 or not all(re.fullmatch("[a-z]+", p) for p in py):
        continue
    try:
        keys = "".join(encode(p) for p in py)
    except (ValueError, IndexError):
        continue
    phon = " ".join(py)
    if len(keys) == 8 and (word, phon) not in seen:
        seen.add((word, phon))
        groups[phon].append(word)

# Break ties among homophones using the base corpus's single-character
# frequencies. Keep the weight low and do not adjust existing dictionary hits.
with (root / "build/four.tsv").open("w") as target:
    for phon, words in groups.items():
        words.sort(key=lambda w: prod(1 + counts[c] for c in w), reverse=True)
        for word in words:
            print(word, phon, 1, sep="\t", file=target)

# Extend single-character recall without giving rare readings word-level boosts.
# Use the same two-key encoding as the rest of the project. The compiled prism
# handles actual conversion, including selection within a partial composition.
def code_for(phon):
    try:
        key = encode(phon)
    except (ValueError, IndexError):
        return None
    return key if re.fullmatch("[a-z]{2}", key) else None


with (root / "build/singles.tsv").open("w") as output:
    for scalar, readings in sorted(PINYIN_DICT.items()):
        if not (scalar == 0x3007 or 0x3400 <= scalar <= 0x9FFF or 0x20000 <= scalar < 0x2F800 or 0x30000 <= scalar <= 0x323AF):
            continue  # exclude private-use glyphs and compatibility duplicates
        word = chr(scalar)
        for reading in readings.split(","):
            phon = to_normal(reading)
            if (word, phon) in seen or not code_for(phon):
                continue
            seen.add((word, phon))
            print(word, phon, 0, sep="\t", file=output)

# A model-independent coverage manifest, also used to test actual Swift paging.
by_code = defaultdict(set)
for word, phon in seen:
    if len(word) == 1 and (key := code_for(phon)):
        by_code[key].add(word)
(root / "build/readings.json").write_text(json.dumps(
    {k: "".join(sorted(v)) for k,v in sorted(by_code.items())},ensure_ascii=False))
license_text = distribution("pypinyin").read_text("licenses/LICENSE.txt")
if not license_text:
    raise RuntimeError("Install pypinyin from requirements.txt")
(root / "build/pypinyin-LICENSE").write_text(license_text)
