"""Re-cut public training text at word boundaries and real changes of script."""
from collections import Counter
import json
import math
import random
import re

import numpy as np

from training.model.key_actions import Alphabet, OUT, ROOT, add
from training.corpus.key_direct_data import held_keys

DATA = ROOT / "data/corpus"
DEST = OUT / "switch-data"
WORD = re.compile("[A-Za-z0-9]+")


def word_breaker(path):
    """Highest-probability segmentation using the local jieba unigram counts."""
    with path.open() as f:
        counts = {word: int(count) for word, count, _ in map(str.split, f)}
    total = sum(counts.values())
    costs = {word: math.log(total / count) for word, count in counts.items()}
    unknown = math.log(total)
    # Keep prefixes so each lookup stops as soon as no longer word can match.
    for word in counts:
        for end in range(2, len(word)):
            costs.setdefault(word[:end], math.inf)

    def boundaries(text):
        n = len(text)
        best = [0.] * (n + 1)
        next_cut = list(range(1, n + 1))
        for i in reversed(range(n)):
            best[i] = costs.get(text[i], unknown) + best[i+1]
            for j in range(i+2, n+1):
                cost = costs.get(text[i:j])
                if cost is None:
                    break
                if cost + best[j] < best[i]:
                    best[i], next_cut[i] = cost + best[j], j
        cuts = [0]
        while cuts[-1] < n:
            cuts.append(next_cut[cuts[-1]])
        return cuts

    return boundaries


def english_sources():
    for i, line in enumerate((DATA / "script-labels.jsonl").open(), 1):
        r = json.loads(line)
        if r["split"] == "train" and "E" in r["mask"]:
            yield r["source"], "script-labels", i, r["target"], r["keys"]
    for i, line in enumerate((OUT / "extra-sources.jsonl").open(), 1):
        source, _, _, left, raw, text = json.loads(line)
        if source == "MDN" and not left:
            yield source, "extra-sources", i, text, raw


def prepare():
    DEST.mkdir(exist_ok=True)
    rng = random.Random(122)
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    held = held_keys()
    segment = word_breaker(DATA / "sources/jieba/jieba-dict.txt")
    seen, buckets, stats = set(), {}, Counter()
    with (DEST / "sources.jsonl").open("w") as manifest:
        def emit(kind, start, end, half=False):
            offset = start if english else start * 2
            stop = end if english else end * 2
            if english:
                offset += sum(not c.isascii() for c in text[:start])
                stop += sum(not c.isascii() for c in text[:end])
            raw = keys[offset:stop-int(half)].lower()
            left = text[max(0, start-12):start].lower()
            target = text[start:end].lower()
            if not raw or raw in held or (left, raw, target) in seen or len(left)+len(raw)>64:
                return
            try:
                add(buckets, "switch", abc, left, raw, target)
            except (ValueError, KeyError):
                stats["unaligned"] += 1
                return
            seen.add((left, raw, target))
            stats[kind] += 1
            stats["context"] += bool(left)
            stats["context3"] += len(left) >= 3
            stats["half"] += half
            print(json.dumps([source, style, file, number, start, end, half, kind]), file=manifest)

        english = True
        for source, file, number, text, keys in english_sources():
            style = {"MDN": "technical", "v2ex": "forum", "lccc": "dialogue"}[source]
            for match in WORD.finditer(text):
                a, b = match.span()
                if not (2 <= b-a <= 16 and match.group().isalpha()):
                    continue
                if a and not text[a-1].isascii():
                    emit("copy", a, b)
                    emit("switch-in", max(0, a-2), b)
                if b < len(text) and not text[b].isascii():
                    end = b
                    while end < min(len(text), b+4) and not text[end].isascii():
                        end += 1
                    emit("switch-out", a, end, rng.random() < .4)
                    if end-b >= 2:
                        emit("after-english", b, end, rng.random() < .4)
        print(stats, flush=True)

        english = False
        file = "modern"
        for number, line in enumerate((DATA / "modern.tsv").open(), 1):
            ref, keys, text = line.rstrip().split("\t")
            if len(text) < 4 or len(keys) != 2*len(text) or rng.random() >= .30:
                continue
            source = ref.partition(":")[0]
            style = ("dialogue" if source in ("lccc", "dulemon", "crosswoz") else
                     "forum" if source in ("v2ex", "tieba") else "technical")
            if len(text) >= 12 and rng.random() < .42:
                emit("long", 0, len(text), rng.random() < .45)
            else:
                cuts = segment(text)
                starts = [i for i in range(1, len(cuts)-1) if len(text)-cuts[i] >= 2]
                if not starts:
                    continue
                i = rng.choice(starts)
                j = min(len(cuts)-1, i+rng.choice([1, 1, 2, 3, 4]))
                if cuts[j]-cuts[i] < 2:
                    j += 1
                emit("phrase", cuts[i], cuts[j], rng.random() < .45)
    arrays = {str(w): np.stack(rows) for (_, w), rows in buckets.items()}
    np.savez_compressed(DEST / "rows.npz", **arrays)
    stats["total"] = len(seen)
    print(stats, flush=True)
    (DEST / "stats.json").write_text(json.dumps(stats))


if __name__ == "__main__":
    prepare()
