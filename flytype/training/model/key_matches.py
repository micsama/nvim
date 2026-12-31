"""Sparse lexicon matches, built solely from the typed keys, never the answer."""
from collections import defaultdict
import json
import math

import numpy as np

from training.model.key_actions import Alphabet, OUT, RUN, START
from training.model.key_lexicon import Hints

LIMIT = 4
CACHE = RUN / "matched-data"


class Matches:
    """A hit references one whole word, with offsets relative to this output key."""
    def __init__(self, abc, lex):
        self.han = defaultdict(list)
        self.english = {}
        self.abc = abc
        self.entries = [(0,)*10]
        for word, raw, count in lex.pairs:
            if len(word) != 2 or len(raw) != 4:
                continue
            for length in (4, 3):
                key = raw[:length]
                a, b = (abc.choices.get(k, "").find(c)
                        for k, c in zip((key[:2], key[2:]), word, strict=True))
                if min(a, b) < 0:
                    continue
                self.han[key].append((count, word, a+2, b+2))
        for key, items in self.han.items():
            selected = []
            for count, word, a, b in sorted(items, reverse=True)[:LIMIT]:
                idx = len(self.entries)
                for j, slot in ((0, a), (2, b)):
                    self.add(j, len(key), slot, word, count, False)
                selected.append(idx)
            self.han[key] = selected

        for key, (_, count) in sorted(lex.words.items()):
            node = self.english
            for c in key:
                node = node.setdefault(c, {})
            node[""] = (count, len(self.entries))
            for j in range(len(key)):
                self.add(j, len(key), 0, key, count, True)
        self.entries = np.asarray(self.entries, dtype=np.float32)

    def add(self, offset, length, slot, word, count, english):
        # Han occupies two slots. Only the emitting key needs the word signal.
        last = offset == length-1 if english else offset == 2
        self.entries.append((offset, length, slot, self.abc.ids[word[0]], self.abc.ids[word[-1]],
                             int(english), math.log1p(count)/5, int(offset == 0), int(last),
                             int(not english and length == 3)))

    def fill(self, raw, dst):
        raw = raw.lower()
        en = [[] for _ in raw]
        for start in range(len(raw)):
            if start+3 <= len(raw):
                key = raw[start:start+4]
                for i, idx in enumerate(self.han.get(key, ())):
                    # Separate first and second roles so overlapping words coexist.
                    dst[start, i] = idx
                    dst[start+2, LIMIT+i] = idx+1
            node = self.english
            for j in range(start, len(raw)):
                node = node.get(raw[j])
                if node is None:
                    break
                if "" in node:
                    freq, idx = node[""]
                    for k in range(start, j+1):
                        en[k].append((j-start+1, freq, idx+k-start))
        for i, options in enumerate(en):
            if options:
                for j, (_, _, idx) in enumerate(sorted(options, reverse=True)[:LIMIT]):
                    dst[i, 2*LIMIT+j] = idx

    def lookup(self, raw):
        hits = np.zeros((len(raw), LIMIT*3), np.int32)
        self.fill(raw, hits)
        return hits


def samples():
    rng = np.random.default_rng(147)
    for name in ("direct-data", "switch-data"):
        with np.load((RUN if name == "switch-data" else OUT) / name / "rows.npz") as data:
            for k in sorted(data.files):
                rows = data[k]
                yield name+"-"+k, rows[rng.permutation(len(rows))[:len(rows)//2]]


def prepare():
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    index = Matches(abc, Hints())
    CACHE.mkdir(parents=True, exist_ok=True)
    np.save(CACHE / "entries.npy", index.entries)
    letters = np.array([ord(c) if c and c.isascii() else 32 for c in abc.tokens], np.uint8)
    for name, rows in samples():
        ids = rows[:, 0]
        starts = (ids == START).argmax(1)+1
        hits = np.zeros((*ids.shape, LIMIT*3), np.int32)
        for i, row in enumerate(letters[ids]):
            start = starts[i]
            raw = row[start:].tobytes().rstrip().decode()
            index.fill(raw, hits[i,start:start+len(raw)])
        np.save(CACHE / (name+".npy"), hits)
        print(name, len(rows), int(hits.any((1,2)).sum()), flush=True)


if __name__ == "__main__":
    prepare()
