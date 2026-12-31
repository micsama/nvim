"""Frequency hints from training documents and jieba. No personal or test input."""
from collections import Counter, defaultdict
import json
from math import log1p
import re

from training.corpus.dataset import ROOT
from training.model.key_actions import OUT

LEXICON = OUT / "hints.json"
DATA = ROOT / "data/corpus"


def prepare():
    from training.corpus.prepare import convert
    spellings = defaultdict(Counter)

    def collect(text):
        for token in re.findall("[a-zA-Z][a-zA-Z0-9]{2,23}", text):
            spellings[token.lower()][token] += 1

    for line in (DATA / "script-labels.jsonl").open():
        r = json.loads(line)
        if r["split"] == "train":
            collect(r["target"])
    # Count a technical utterance once across paired endings and case variants.
    seen = {}
    for line in (OUT / "extra-sources.jsonl").open():
        source, _, doc, left, _, text = json.loads(line)
        if source == "MDN":
            full = left+text
            k = (doc, full.lower())
            if k not in seen or full != full.lower():
                seen[k] = full
    for full in seen.values():
        collect(full)
    words = {}
    for key, variants in spellings.items():
        if sum(variants.values()) < 3:
            continue
        marked = Counter({k: n for k, n in variants.items() if any(c.isupper() for c in k[1:])})
        words[key] = [(marked or variants).most_common(1)[0][0], sum(variants.values())]
    pairs = []
    for line in (DATA / "sources/jieba/jieba-dict.txt").open():
        text, count, _ = line.split()
        if int(count) >= 10 and re.fullmatch("[一-鿿]{2}", text):
            try:
                pairs.append([text, convert(text)["keys"], int(count)])
            except ValueError:
                continue
    LEXICON.write_text(json.dumps([words, pairs], ensure_ascii=False))
    print(len(words), "English spellings", len(pairs), "Han words")


class Hints:
    def __init__(self):
        self.words, self.pairs = json.loads(LEXICON.read_text())
        self.trie = {}
        for key, (_, freq) in self.words.items():
            node = self.trie
            for c in key:
                node = node.setdefault(c, {})
            node[""] = round(100*log1p(freq))

    def spelling(self, raw):
        return self.words[raw][0] if raw in self.words else raw

    def english(self, raw):
        # Raw span coverage, independent of the predicted / reference boundaries.
        keys = raw.lower()
        hits = [0]*len(keys)
        for start in range(len(keys)):
            node = self.trie
            for i in range(start, len(keys)):
                node = node.get(keys[i])
                if node is None:
                    break
                if "" in node:
                    for j in range(start, i+1):
                        hits[j] = max(hits[j], node[""])
        return hits


if __name__ == "__main__":
    prepare()


def cache_english():
    """Save per-key dictionary coverage alongside the local training arrays."""
    import numpy as np
    from training.model.key_actions import Alphabet, START

    hints = Hints()
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    letters = np.array([ord(c) if c and c.isascii() else 32 for c in abc.tokens], np.uint8)
    for split in ("dev", "train", "extra"):
        for path in sorted(OUT.glob(split+"-*.npy")):
            ids = np.load(path, mmap_mode="r")[:, 0]
            hits = np.zeros_like(ids)
            starts = (ids == START).argmax(1)+1
            for i, row in enumerate(letters[ids]):
                a = starts[i]
                raw = row[a:].tobytes().rstrip().decode()
                hits[i, a:a+len(raw)] = hints.english(raw)
            np.save(OUT / ("hits-"+path.name), hits)
            print(path.name, flush=True)
