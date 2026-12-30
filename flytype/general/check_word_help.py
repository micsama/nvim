"""Paired, inference-only dictionary replay. Never modify trained weights or saved lexicons."""
import argparse
from collections import Counter, defaultdict

import torch

from general.check_span import cases
from general.span_search import Decoder, decode


def measure(counts, gold, a, b):
    old, new = a[0] in gold, b[0] in gold
    counts.update(n=1, first=int(new), three=int(not gold.isdisjoint(b[:3])),
                  gain=int(new and not old), lost=int(old and not new))


def paired(model, local):
    rows = list(cases(local))
    stats = defaultdict(Counter)
    for i in range(0,len(rows),32):
        batch = rows[i:i+32]
        queries = [(l,k) for _,l,k,_ in batch]
        bare = model.model.frozen.search(queries, words=False)
        for (group,left,raw,gold), original, (ranked, lp, pairs) in zip(
                batch, bare, model.infer(queries), strict=True):
            # Same key legality constraints throughout. No UI insertions.
            plain = [p[1] for p in original]
            full = [p[1] for p in ranked]
            words = [p[1] for p in decode(model.abc,raw,lp,pairs)]
            names = [group] if local else (["mixed", group] if group.startswith("mixed-dev/") else ["dialogue"])
            for name in names:
                for method, choices in (("bare",plain),("words",words),("full",full)):
                    measure(stats[name, method],gold,plain,choices)
    for (group, method), counts in sorted(stats.items()):
        print(group, method, dict(counts), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    model = Decoder("joint")
    paired(model, args.local)
