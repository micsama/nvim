"""Paired dev replay with and without the frozen lexical and contextual heads."""
from collections import Counter, defaultdict
import json

import torch

from general.check_denoise import decode
from general.check_span import cases
from general.span_search import Decoder


@torch.no_grad()
def replay(decoder, rows):
    result = []
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        queries = [(left, raw) for _, left, raw, _ in batch]
        direct = next(decode(decoder.model.frozen.base, queries, rounds=1))
        for row, bare, (joint, _, _) in zip(batch, direct, decoder.infer(queries), strict=True):
            _, left, raw, gold = row
            scores = {}
            for mode, ranked in (("base", bare), ("joint", joint)):
                texts = [p[1] for p in ranked[:3]]
                for text in texts:
                    decoder.abc.align(left, raw, text)
                scores[mode] = (texts[0] in gold, not gold.isdisjoint(texts))
            result.append(scores)
    return result


def evaluate():
    rows = list(cases(False))
    before = replay(Decoder("joint"), rows)
    after = replay(Decoder("direct"), rows)
    stats = defaultdict(Counter)
    for (group, *_), old, new in zip(rows, before, after, strict=True):
        corpus = "mixed" if group.startswith("mixed-dev/") else "dialogue"
        for mode in old:
            a, a3 = old[mode]
            b, b3 = new[mode]
            for key in (group, corpus):
                stats[mode, key].update(n=1, old=int(a), new=int(b), old3=int(a3), new3=int(b3),
                                        gained=int(b and not a), lost=int(a and not b))
    for key, counts in sorted(stats.items()):
        print(*key, json.dumps(counts))


if __name__ == "__main__":
    torch.set_num_threads(1)
    evaluate()
