"""Build the full-pinyin lookup from the same encoder as training."""
from collections import defaultdict
import json
from pypinyin.constants import PINYIN_DICT
from pypinyin.contrib.tone_convert import to_normal
from general.prepare import encode, root


if __name__ == "__main__":
    table = defaultdict(set)
    for variants in PINYIN_DICT.values():
        for syllable in variants.split(","):
            pinyin = to_normal(syllable)
            try:
                key = encode(pinyin)
            except ValueError:
                continue
            if len(key) == 2 and key.isascii() and key.isalpha():
                table[key].add(pinyin)
    result = {k:"/".join(sorted(v)) for k,v in table.items()}
    path = root / "private/review/pinyin.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, sort_keys=True))
