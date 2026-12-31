"""Build the full-pinyin lookup from the same encoder as training."""
from collections import defaultdict
from functools import cache
import json
import re
import sys
from pypinyin.constants import PINYIN_DICT
from pypinyin.contrib.tone_convert import to_normal
from training.corpus.prepare import encode, root
from training.model.key_actions import ALIASES


@cache
def lookup():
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
    return {k: "/".join(sorted(v)) for k, v in table.items()}


def full_pinyin(keys):
    keys = "".join(keys.split()).lower()
    if not re.fullmatch("[a-z]+", keys):
        raise ValueError("需要小鹤双拼字母")
    parts = []
    for i in range(0, len(keys), 2):
        code = keys[i:i + 2]
        if len(code) == 1:
            parts.append({"v": "zh", "i": "ch", "u": "sh"}.get(code, code) + "*")
        else:
            parts.append(lookup().get(ALIASES.get(code, code), f"[{code}?]").replace("v", "ü"))
    return " ".join(parts)


if __name__ == "__main__":
    if sys.argv[1:]:
        for keys in sys.argv[1:]:
            print(full_pinyin(keys))
        sys.exit()
    # Keep the original no-argument export for the offline benchmarks.
    result = lookup()
    path = root / "private/review/pinyin.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, sort_keys=True))
