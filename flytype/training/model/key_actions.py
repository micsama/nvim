"""Monotone output actions for raw keys. No word retrieval or typo edits."""
from collections import Counter
import json
import random
import string

import numpy as np

import os

from training.corpus.dataset import ROOT

OUT = ROOT / "private/key-actions"
# FLYTYPE_RUN=<name> writes regenerated switch data, its caches and new stages under
# runs/<name>/, leaving the installed model's inputs untouched. Loads fall back to OUT.
RUN = OUT / "runs" / os.environ["FLYTYPE_RUN"] if os.environ.get("FLYTYPE_RUN") else OUT
PAD, START, UNKNOWN = range(3)
COPY = 0
# Zero initial followed by the final key, alongside the usual two-letter spelling.
ALIASES = {"ad": "ai", "aj": "an", "ac": "ao", "ew": "ei", "ef": "en", "oz": "ou"}


def han_keys(raw):
    """Normalize a Han span only, starting at its own syllable boundary."""
    return "".join(ALIASES.get(raw[i:i+2], raw[i:i+2]) for i in range(0, len(raw), 2))


class Alphabet:
    def __init__(self, table):
        self.tokens = ["", "", ""] + list(string.ascii_letters + string.digits + string.punctuation)
        self.tokens += sorted(set("".join(table.values())))
        self.ids = {c: i for i, c in enumerate(self.tokens) if c}
        self.choices = {"": ""}
        self.choices.update((k, v) for k, v in sorted(table.items()) if len(k) == 2)
        for initial in sorted({k[0] for k in table if k}):
            self.choices[initial] = "".join(dict.fromkeys(
                c for k in sorted(table) if k.startswith(initial) for c in table[k]))
        self.index = {k: i for i, k in enumerate(self.choices)}

    def input(self, left, raw):
        return ([self.ids.get(c, UNKNOWN) for c in left[-32:]] + [START] +
                [self.ids[c] for c in raw])

    def code(self, raw, pos):
        # A one-key reading is legal only at the very end.
        return self.index.get(raw[pos:pos+2], 0)

    def legal(self):
        # Slot zero copies a key. Other slots name a particular legal character.
        ids = np.full((len(self.choices), 1 + max(map(len, self.choices.values()))), -1, np.int64)
        ids[:, 0] = COPY
        for i, chars in enumerate(self.choices.values()):
            ids[i, 1:len(chars)+1] = [self.ids[c] for c in chars]
        return ids

    def align(self, left, raw, target):
        """At each output step store input offset, previous token, code and action slot."""
        offset = min(len(left), 32) + 1
        pos, prev = 0, START
        steps = []
        for c in target:
            k = raw[pos:pos+2]
            if c.isascii():
                if not k or k[0] != c:
                    raise ValueError("literal must match the original key")
                slot, width = COPY, 1
            else:
                k = ALIASES.get(k, k)
                slot, width = self.choices.get(k, "").index(c) + 1, len(k)
            steps.append((offset + pos, prev, self.index.get(k, 0), slot))
            pos += width
            prev = self.ids[c]
        if pos != len(raw):
            raise ValueError("unconsumed keys")
        return steps


def paired_rows(abc, rows):
    """Give the same legal slots to both spellings, preserving every literal action."""
    second = np.zeros(len(abc.choices), np.int16)
    copies = np.zeros((128, 128), np.int16)
    for alias, canonical in ALIASES.items():
        index = abc.index[canonical]
        second[index] = abc.ids[alias[1]]
        copies[abc.ids[alias[0]], abc.ids[alias[1]]] = index
    for part in rows:
        # Cached Latin examples can predate the additional legal Han actions.
        r, j = np.nonzero((part[:, 4] == 0) & (part[:, 3] == 0))
        pos = part[r, 1, j]
        new = copies[part[r, 0, pos], part[r, 0, np.minimum(pos+1, part.shape[-1]-1)]]
        r, j = r[new > 0], j[new > 0]
        if len(r):
            part = part.copy()
            part[r, 3, j] = new[new > 0]
        yield part
        r, j = np.nonzero((part[:, 4] > 0) & (second[part[:, 3]] != 0))
        if len(r):
            source, dest = np.unique(r, return_inverse=True)
            paired = part[source]
            paired[dest, 0, part[r, 1, j]+1] = second[part[r, 3, j]]
            yield paired


def reserved():
    for part in ("dev", "test"):
        for line in (ROOT / f"private/mixed-v1/{part}.jsonl").open():
            yield json.loads(line)["raw"].lower()


def add(buckets, split, abc, left, keys, text):
    ids = abc.input(left, keys)
    steps = abc.align(left, keys, text)
    width = next(n for n in (9, 17, 25, 33, 49, 65) if len(ids) <= n)
    sample = np.zeros((5, width), np.int16)
    sample[0, :len(ids)] = ids
    sample[4] = -100
    sample[1:, :len(steps)] = np.asarray(steps).T
    buckets.setdefault((split, width), []).append(sample)


def prepare():
    from training.corpus.mixed_benchmark import LABELS, typed, variants

    table = json.loads((ROOT / "private/cursor-modern/config.json").read_text())["table"]
    abc = Alphabet(table)
    blocked = set(reserved())
    for line in LABELS.open():
        row = json.loads(line)
        if row["split"] == "dev":
            blocked.update(k for k, _ in variants(row["keys"], row["mask"]))
    rng = random.Random(17)
    counts = Counter()
    buckets = {}
    for line in LABELS.open():
        r = json.loads(line)
        parts = r["alignment"]
        if any(not t.isascii() and t not in table.get(k, "") for t, k in parts):
            counts["outside_table", r["split"]] += 1
            continue
        # Use only real Chinese/English boundaries when moving the caret.
        cut = 0
        if r["split"] == "train" and len(parts) > 1 and rng.random() < .25:
            trial = rng.randrange(1, len(parts))
            suffix = "".join(k for _, k in parts[trial:])
            if suffix not in blocked and suffix[:-1] not in blocked:
                cut = trial
        left = "".join(t for t, _ in parts[:cut])
        raw = typed(r)[sum(len(k) for _, k in parts[:cut]):]
        text = "".join(t for t, _ in parts[cut:])
        # Exact copy only. Do not demand uppercase recovery from lowercase input.
        if rng.random() < .5:
            raw, text = raw.lower(), text.lower()
        for half in range(2 if not text[-1].isascii() else 1):
            keys = raw[:-1] if half else raw
            add(buckets, r["split"], abc, left, keys, text)
            counts[r["split"], r["source"], "half" if half else "full"] += 1
    OUT.mkdir(exist_ok=True)
    (OUT / "table.json").write_text(json.dumps(table, ensure_ascii=False))
    for (part, width), rows in sorted(buckets.items()):
        np.save(OUT / f"{part}-{width}.npy", np.stack(rows))
    print(counts)


if __name__ == "__main__":
    prepare()
