"""Cache actual complete predictions for fitting a small listwise model on train only."""
import json
import numpy as np
import torch

from general.key_actions import OUT, START
from general.span_search import Decoder

CACHE = OUT / "switch-large/rank-train.jsonl"


def unpack(abc, row):
    ids, pos, _, _, labels = row
    start = int(np.argmax(ids == START))
    left = "".join(abc.tokens[i] for i in ids[:start])
    raw = "".join(abc.tokens[i] for i in ids[start+1:])
    chars = []
    for p, y in zip(pos, labels):
        if y < 0:
            break
        i = int(p)-start-1
        chars.append(raw[i] if not y else abc.choices[raw[i:i+2]][y-1])
    return left, raw, "".join(chars)


def cache():
    torch.set_num_threads(1)
    model = Decoder("switch")
    rng = np.random.default_rng(124)
    saved = 0
    with np.load(OUT / "switch-data/rows.npz") as data, CACHE.open("w") as f:
        for k in data.files:
            rows = data[k]
            ids = rng.permutation(len(rows))[:round(len(rows)*.026)]
            for i in range(0, len(ids), 32):
                batch = [unpack(model.abc, rows[j]) for j in ids[i:i+32]]
                outputs = model.infer([(l, r) for l, r, _ in batch])
                for (left, raw, gold), (paths, _, _) in zip(batch, outputs, strict=True):
                    if len(paths) > 1 and any(t == gold for _, t in paths):
                        print(json.dumps([left, raw, gold, paths], ensure_ascii=False), file=f)
                        saved += 1
            print(k, len(ids), saved, flush=True)



def ambiguous_train(model):
    """Find naturally typed Chinese competitors for Latin words, excluding held keys."""
    from collections import Counter
    from general.key_direct_data import held_keys
    from general.key_actions import ROOT
    blocked = held_keys()
    vocab = set(model.lex.english) - blocked
    vocab = {k for k in vocab if 2 <= len(k) <= 6 and k.isalpha()
             and all(model.abc.choices.get(k[i:i+2]) for i in range(0,len(k),2))}
    lengths = sorted({len(k) for k in vocab})
    counts = Counter()
    seen = set()
    for line in (ROOT / "data/corpus/modern.tsv").open():
        _, keys, text = line.rstrip().split("\t")
        for i in range(1, len(text)):
            for size in lengths:
                raw = keys[2*i:2*i+size]
                if len(raw) != size or raw not in vocab or counts[raw] >= 5:
                    continue
                gold = text[i:i+(size+1)//2]
                left = text[max(0,i-12):i]
                if (left, raw) in seen:
                    continue
                if any(c not in model.abc.choices.get(raw[2*j:2*j+2],"") for j,c in enumerate(gold)):
                    continue
                seen.add((left, raw))
                counts[raw] += 1
                yield left, raw, gold


def initial_windows(model):
    """Balance the heavy emphasis on nonempty left contexts in switch-data."""
    from general.key_direct_data import held_keys
    rng = np.random.default_rng(125)
    with np.load(OUT / "direct-data/rows.npz") as data:
        for k, limit in (("9", 4608), ("17", 1536), ("25", 768)):
            rows = data[k]
            indices = np.flatnonzero(rows[:, 0, 0] == START)
            for i in rng.permutation(indices)[:limit]:
                yield unpack(model.abc, rows[i])
    blocked = held_keys()
    words = sorted(k for k in model.lex.english if k.isalpha() and k not in blocked)
    for word in rng.permutation(words)[:768]:
        yield "", str(word), str(word)


def additional(source, name):
    torch.set_num_threads(1)
    model = Decoder("switch")
    rows = list(source(model))
    print(name, len(rows), len(set(k for _, k, _ in rows)), flush=True)
    with CACHE.with_name(name).open("w") as f:
        for i in range(0, len(rows), 32):
            part = rows[i:i+32]
            outputs = model.infer([(l, k) for l, k, _ in part])
            for (l, k, gold), (paths, _, _) in zip(part, outputs, strict=True):
                if any(t == gold for _, t in paths):
                    print(json.dumps([l, k, gold, paths], ensure_ascii=False), file=f)


if __name__ == "__main__":
    cache()
    additional(ambiguous_train, "rank-hard.jsonl")
    additional(initial_windows, "rank-start.jsonl")
