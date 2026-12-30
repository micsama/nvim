"""Score competing complete paths jointly, including changes of script."""
from collections import Counter
import json
import math
import re

import numpy as np
import torch
from torch.nn import functional as F

from general.key_actions import OUT, ROOT
from general.key_context import WIDTH
from general.key_rank_data import CACHE

DIR = OUT / "switch-large"
COUNTS = DIR / "rank-counts.json"
CONFIG = DIR / "rank.json"
FEATURES = 30
LATIN = re.compile("[a-zA-Z0-9]+")


def prepare():
    from general.key_switch_data import english_sources
    triples = Counter()
    for line in (ROOT / "data/corpus/modern.tsv").open():
        text = line.rstrip().split("\t")[2]
        triples.update(text[i:i+3] for i in range(len(text)-2))
    # Preserve adjacent Chinese characters around switches, pool English
    # spellings by script to support unseen words and their inflections.
    shapes = set()
    for _, _, _, text, _ in english_sources():
        shapes.add(LATIN.sub("#", text))
    for shape in sorted(shapes):
        for n in (2, 3):
            triples.update(shape[i:i+n] for i in range(len(shape)-n+1) if "#" in shape[i:i+n])
    counts = {t: round(math.log1p(v), 5) for t, v in triples.items() if v >= 4}
    COUNTS.write_text(json.dumps(counts, ensure_ascii=False))
    print("contexts", len(counts), flush=True)


class Ranker:
    def __init__(self, ctx, lex, *, training=False):
        self.counts = ctx.counts
        self.counts.update(json.loads(COUNTS.read_text()))
        self.lex = lex
        if not training:
            self.weights = np.asarray(json.loads(CONFIG.read_text()))

    def features(self, left, text):
        words = LATIN.findall(text.lower())
        prefix = LATIN.sub("#", left[-12:])[-2:]
        shape = prefix + LATIN.sub("#", text)
        log = self.counts.get
        features = np.zeros(FEATURES)
        for i in range(len(prefix), len(shape)):
            c = shape[i]
            if i:
                a = shape[i-1]
                v = log(a+c, 0.)
                if "#" in (a, c):
                    j = 10 if c == "#" else 12
                    features[j] += v
                    features[j+1] += 1
                else:
                    j = 0 if i == len(prefix) else 3
                    features[j] += v
                    features[j+1] += log(a, 0.)+log(c, 0.)
                    features[j+2] += v > 0.
            if i >= 2:
                val = log(shape[i-2:i+1], 0.)
                j = 6 if i == len(prefix) else 8
                features[j] += val
                features[j+1] += val > 0
        for word in words:
            features[14] += len(word)
            features[15] += len(word) == 1
            features[16] += word in self.lex.english
            features[17] += math.log1p(self.lex.english.get(word, ("", 0))[1])
        features[18] = text.isascii()
        features[19] = bool(words and left)
        features[20] = bool(words and "#" in prefix)
        features[21] = bool(words and not text.isascii())
        features[22] = self.lex.frequency.get(text, 0) > 0
        # Without committed text, unigram and bigram frequencies supply
        # different evidence than they do in a sentence.
        if not prefix:
            features[23:26] = features[3:6]
            features[26] = math.log1p(self.lex.frequency.get(text, 0))
            features[27] = log(text[0], 0.)
            features[28] = log(text[-1], 0.)
            features[29] = text.isascii()
        return features

    def rank(self, left, scored):
        return sorted(scored, key=lambda p: p[0] + self.features(left, p[1]) @ self.weights,
                      reverse=True)


def fit():
    from general.span_search import Decoder
    torch.set_num_threads(1)
    model = Decoder("switch")
    head = Ranker(model.context, model.lex, training=True)
    rows = [json.loads(line) for f in (CACHE, CACHE.with_name("rank-hard.jsonl"), CACHE.with_name("rank-start.jsonl"))
            for line in f.open()]
    scores = torch.full((len(rows), WIDTH), -1e6)
    x = np.zeros((len(rows), WIDTH, FEATURES), np.float32)
    labels = torch.zeros(len(rows), dtype=torch.long)
    for i, (left, _, gold, paths) in enumerate(rows):
        for j, (score, text) in enumerate(paths):
            scores[i,j] = score
            x[i,j] = head.features(left, text)
            if text == gold:
                labels[i] = j
    features = torch.from_numpy(x)
    w = torch.nn.Parameter(torch.zeros(features.shape[-1]))
    opt = torch.optim.LBFGS([w], max_iter=100, line_search_fn="strong_wolfe")

    def loss():
        opt.zero_grad()
        value = F.cross_entropy(scores + features @ w, labels) + .002 * w.square().sum()
        value.backward()
        return value

    opt.step(loss)
    print("training", len(rows), loss().item(), w.tolist())
    CONFIG.write_text(json.dumps(w.tolist()))


if __name__ == "__main__":
    prepare()
    fit()
