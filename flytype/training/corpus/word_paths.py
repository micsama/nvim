"""Retrieve public terms matching each path and simulate real homophone conflicts."""

from collections import Counter, defaultdict
import json
import math
import random

import numpy as np

from training.corpus.context_windows import CACHE, DATA, SEED
from training.corpus.key_switch_data import word_breaker, personal_probes
from training.model.joint_lexicon import Lexicon, PUBLIC_LIMIT
from training.model.key_actions import Alphabet, OUT, han_keys


def simulate():
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    lex = Lexicon(abc)
    rng = random.Random(SEED)
    segment = word_breaker(DATA / "sources/jieba/jieba-dict.txt")
    reserved = personal_probes()
    meta = np.load(CACHE / "meta.npy", mmap_mode="r")
    starts = np.nonzero(meta[:, 1] == 0)[0]
    by_line = np.empty(len(starts), np.int32)
    by_line[meta[starts, 0]] = starts
    possible = defaultdict(Counter)
    examples = []
    for line, r in enumerate(map(json.loads, (CACHE / "train.jsonl").open())):
        raw, text = han_keys(r["keys"]), r["target"]
        if len(text) < 2:
            continue
        cuts = segment(text)
        choices = [(a, b) for a, b in zip(cuts, cuts[1:]) if 2 <= b - a <= 4]
        if not choices or rng.random() < 0.46:
            a = rng.randrange(len(text) - 1)
            b = min(len(text), a + rng.choice((2, 2, 2, 3, 4)))
        else:
            a, b = rng.choice(choices)
        word, code = text[a:b], raw[2 * a : 2 * b]
        examples.append((int(by_line[line]) + a, code, word))
        possible[code][word] += 1
    stats = Counter()
    rows, values = [], []
    for start, code, gold in examples:
        public = {word: (items[0][1], items[0][2]) for word, items in lex.groups.get(code, ())}
        others = [word for word, _ in possible[code].most_common(10) if word != gold]
        if not others or rng.random() < 0.45:
            real = [w for w in public if w != gold and not reserved.search(w)]
            if real:
                others = real
        # Do not manufacture incorrect strings. A negative is another attested
        # term for the same keys, or is omitted when there is no such term.
        for word in [gold] + ([rng.choice(others)] if others else []):
            count = rng.choice((1, 2, 4, 8))
            strength = min(1.0, 1.05 * math.log2(1 + count) / 3.2)
            if len(code) % 2:
                strength *= rng.choice((0.75, 0.55))
            freq, relative = public.get(word, (0.0, 0.0))
            ids = tuple(abc.ids[c] for c in word) + (0,) * (4 - len(word))
            stats["correct" if word == gold else "conflict", bool(freq)] += 1
            for j, c in enumerate(word):
                # A memory can contribute only until its prefix disagrees with
                # the actual preceding output on the teacher-forced path.
                rows.append((start, j, *ids))
                values.append(
                    (
                        strength,
                        freq,
                        relative,
                        len(word) / 4,
                        len(code) % 2,
                        len(word) == int(meta[start, 2]) + 1,
                        int(c == gold[j]),
                    )
                )
                if c != gold[j]:
                    break
    np.save(CACHE / "memory_ids.npy", np.asarray(rows, np.int32))
    np.save(CACHE / "memory_info.npy", np.asarray(values, np.float32))
    print("selected", len(examples), "actions", len(rows), "by sign and in public", stats)


def match_prefixes(folder, meta):
    """Store earlier word starts only while the generated prefix agrees."""

    def load(name):
        return np.load(folder / f"{name}.npy", mmap_mode="r")

    terms, info = map(load, ("term_ids", "term_info"))
    n = len(meta)
    output = np.lib.format.open_memmap(
        folder / "paths.npy", mode="w+", shape=(n, PUBLIC_LIMIT), dtype=np.int32
    )
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    gold = abc.legal()[meta[:, 5], meta[:, 6]]
    counts = Counter()
    for start in range(0, n, 8192):
        i = np.arange(start, min(start + 8192, n))
        refs = output[i[0] : i[-1] + 1]
        filled = np.zeros(len(i), np.int32)
        for step in (3, 2, 1, 0):
            begin = np.maximum(i - step, 0)
            active = (meta[i, 1:2] >= step) & (info[begin, :, 4] > step)
            for j in range(step):
                active &= terms[begin, :, j] == gold[begin + j, None]
            r, c = np.nonzero(active)
            slot = (np.cumsum(active, axis=1) + filled[:, None] - 1)[r, c]
            keep = slot < PUBLIC_LIMIT
            refs[r[keep], slot[keep]] = 1 + begin[r[keep]] * PUBLIC_LIMIT + c[keep]
            filled += active.sum(1).astype(np.int32)
            counts[step] += int(keep.sum())
        counts["positions"] += int((filled > 0).sum())
    print(counts)


if __name__ == "__main__":
    simulate()
