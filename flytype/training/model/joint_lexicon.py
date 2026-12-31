"""Key-only phrase retrieval. Training uses synthetic preferences, never the live store."""
from collections import defaultdict
import json
from math import log1p
import random
import re

import numpy as np

from training.model.key_actions import Alphabet, OUT, RUN, han_keys
from training.model.key_lexicon import DATA, Hints
from training.model.key_matches import samples

ROOT = RUN / "joint-lexicon"
PUBLIC = OUT / "joint-lexicon/public.tsv"
PUBLIC_LIMIT, PERSONAL_LIMIT = 8, 2
WIDTH = PUBLIC_LIMIT + PERSONAL_LIMIT


def build():
    from training.corpus.prepare import convert
    ROOT.mkdir(exist_ok=True)
    items = list(Hints().pairs)
    for line in (DATA / "sources/jieba/jieba-dict.txt").open():
        text, count, _ = line.split()
        if int(count) >= 10 and re.fullmatch("[一-鿿]{3,4}", text):
            try:
                items.append((text, convert(text)["keys"], int(count)))
            except ValueError:
                continue
    with PUBLIC.open("w") as f:
        for text, raw, count in items:
            print(raw, text, count, sep="\t", file=f)
    print("jieba", len(items), flush=True)


class Lexicon:
    def __init__(self, abc):
        self.abc = abc
        self.groups = {}
        self.personal = {}
        self.enabled = True
        groups = defaultdict(list)
        for line in PUBLIC.open():
            raw, word, count = line.split()
            for code in (raw, raw[:-1]):
                groups[code].append((int(count), word))
        for code, items in groups.items():
            self.add_group(code, sorted(items, reverse=True)[:PUBLIC_LIMIT])

    def add_group(self, code, items):
        result = []
        for n, word in items:
            term = self.term(code, word, n, items[0][0], 0)
            if term:
                result.append(term)
        self.groups[code] = result

    def term(self, code, word, count, top, strength):
        if len(code) not in (2*len(word), 2*len(word)-1) or not 2 <= len(word) <= 12:
            return None
        slots = [self.abc.choices.get(code[2*i:2*i+2], "").find(c)+1 for i,c in enumerate(word)]
        if not all(slots):
            return None
        return word, [(slot, log1p(count)/5, (log1p(count)-log1p(top))/5,
                       strength, float(i == 0), float(i == len(word)-1),
                       len(code)%2, min(len(word), 4)/4, i/(len(word)-1))
                      for i,slot in enumerate(slots)]

    def remember(self, raw, word, strength):
        """Strength is the decayed local evidence, normalized to [0, 1]."""
        raw = han_keys(raw)
        if not 0 < strength <= 1:
            raise ValueError("invalid strength")
        for code in ([raw, raw[:-1]] if len(raw)%2 == 0 else [raw]):
            weight = (0.75 if code == raw else 0.55) if len(code)%2 else 1.
            entry = self.term(code, word, 0, 0, strength * weight)
            if entry:
                self.personal.setdefault(code, {})[word] = entry

    def lookup(self, raw, simulated=None):
        result = [[] for _ in raw]
        if not self.enabled:
            return result
        for start in range(len(raw)-2):
            span = han_keys(raw[start:start+(24 if self.personal else 8)])
            def add(term):
                word, entries = term
                for i, features in enumerate(entries):
                    result[start+2*i].append((word[:i], features))

            # A half syllable is legal only at the very end of the composition.
            for size in (8, 6, 4):
                code = span[:size]
                if len(code) >= size-1:
                    for term in self.groups.get(code, ()):
                        add(term)
            if self.personal:
                for size in range(4, min(24,len(raw)-start+1)+1, 2):
                    for term in self.personal.get(span[:size], {}).values():
                        add(term)
            if simulated and start in simulated:
                add(simulated[start])
        return result


def select(matches, prefix):
    personal, public = [], []
    for need, features in matches:
        if prefix.endswith(need):
            (personal if features[3] else public).append(features)
    personal.sort(key=lambda f: -f[3])
    return personal[:PERSONAL_LIMIT] + public[:PUBLIC_LIMIT]


def simulate(lex, rng, raw, target, offsets):
    """Training-only augmentation: both prior confirmations and conflicting memories."""
    if rng.random() > .42:
        return {}
    starts = [i for i in range(len(target)-1) if not target[i].isascii() and not target[i+1].isascii()]
    if not starts:
        return {}
    i = rng.choice(starts)
    start = offsets[i]
    length = rng.choice((2, 2, 2, 3, 4))
    word = target[i:i+length]
    while any(c.isascii() for c in word):
        word = word[:-1]
    code = raw[start:start+2*len(word)]
    strength = rng.choice((.33, .52, .75, 1.))
    # Add plausible homophones as distractors. A memory does not force a choice.
    if rng.random() < .27:
        code = code[:4]
        others = [w for w,_ in lex.groups.get(code, ()) if w != word[:2]]
        if not others:
            return {}
        word = rng.choice(others)
        strength = rng.choice((.33, .33, .52, .75, 1.))
    entry = lex.term(code, word, 0, 0, strength)
    return {start: entry} if entry else {}


def prepare():
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    lex = Lexicon(abc)
    ROOT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(541)
    labels = list(abc.choices.values())
    # Save table indices, not dense floats for every padded position.
    entries = {(0.,)*9: 0}
    for name, rows in samples():
        dst = np.zeros((len(rows), WIDTH, rows.shape[-1]), np.int32)
        simulated = 0
        for r, (ids, pos, _, code, slot) in enumerate(rows.tolist()):
            start = pos[0]
            raw = "".join(abc.tokens[i] for i in ids[start:])
            length = slot.index(-100)
            target = "".join(labels[code[i]][a-1] if a else abc.tokens[ids[pos[i]]]
                             for i, a in enumerate(slot[:length]))
            offsets = [at-start for at in pos[:length]]
            memory = simulate(lex, rng, raw, target, offsets)
            simulated += bool(memory)
            matches = lex.lookup(raw, memory)
            for j, off in enumerate(offsets):
                if matches[off]:
                    for k, features in enumerate(select(matches[off], target[:j])):
                        dst[r,k,j] = entries.setdefault(features, len(entries))
        np.save(ROOT / (name+".npy"), dst)
        print(name, len(rows), "simulated", simulated, "table", len(entries), flush=True)
    np.save(ROOT / "entries.npy", np.array(list(entries), dtype=np.float32))


if __name__ == "__main__":
    build()
    prepare()
