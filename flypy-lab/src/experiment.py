"""Train an averaged structured perceptron for synthetic Z/E key alignment."""

from collections import Counter
from pathlib import Path
from time import perf_counter_ns
from random import Random
import json, re

root = Path(__file__).resolve().parents[1]


def spans(y):
    return {m.span() for m in re.finditer("E+", y)}


def prepare(x, vocab, local):
    n = len(x)
    a = "^^^" + x + "$$$"
    features = []
    matches = [[] for _ in x]
    for i in range(n):
        for j in range(i + 2, min(n, i + 25) + 1):
            if x[i:j] in vocab:
                for t in range(i, j):
                    matches[t].append("D" + str(min(6, j - i)))
    for i, c in enumerate(x):
        f = ["bias", "k" + c] + matches[i]
        if local:
            for w in (2, 3, 4):
                f.extend(str(k) + ":" + a[i + 3 - k : i + 3 - k + w] for k in range(w))
        features.append(f)
    return features


def decode(f, w):
    # Each Z edge consumes two keys. E edges consume one key.
    n = len(f)
    best = [{"^": (0, "")}] + [{} for _ in f]
    for i in range(n):
        dest = best[i + 1]
        for t, size, gain in [
            ("E", 1, sum(w.get(k, 0) for k in f[i])),
            ("Z", 2, w.get("z" + f[i - 1][1] + f[i][1], 0)),
        ]:
            if i + 1 < size:
                continue
            prev = best[i + 1 - size]
            v, b = max((prev[p][0] + w.get(">" + p + t, 0), p) for p in prev)
            dest[t] = (v + gain, b)
    t = max(best[n], key=lambda p: best[n][p][0])
    out = []
    while n:
        step = 1 if t == "E" else 2
        out.append(t * step)
        t = best[n][t][1]
        n -= step
    return "".join(reversed(out))


def active(f, y):
    p = "^"
    i = 0
    while i < len(y):
        t = y[i]
        yield ">" + p + t
        if t == "E":
            yield from f[i]
            i += 1
        else:
            yield "z" + f[i][1] + f[i + 1][1]
            i += 2
        p = t


def train(rows, vocab, local):
    seq = [(prepare(r["keys"], vocab, local), r["mask"]) for r in rows]
    w = Counter()
    total = Counter()
    rng = Random(42)
    step = 0
    for epoch in range(6):
        rng.shuffle(seq)
        for f, y in seq:
            guess = decode(f, w)
            if y != guess:
                for label, sign in [(y, 1), (guess, -1)]:
                    for k in active(f, label):
                        w[k] += sign
                        total[k] += sign * step
            step += 1
    return {k: v - total[k] / step for k, v in w.items()}


def predict(x, model):
    return decode(prepare(x, model["vocab"], model["local"]), model["weights"])


def evaluate(rows, m):
    c = Counter()
    times = []
    for r in rows:
        x, y = r["keys"], r["mask"]
        start = perf_counter_ns()
        z = predict(x, m)
        times.append((perf_counter_ns() - start) / 1e6)
        gold, pred = spans(y), spans(z)
        c["correct_spans"] += len(gold & pred)
        c["true_spans"] += len(gold)
        c["pred_spans"] += len(pred)
        c["mixed_exact" if gold else "zh_exact"] += int(y == z)
        c["mixed" if gold else "zh"] += 1
        for i, j in gold:
            label = "seen" if x[i:j] in m["vocab"] else "new"
            c[label] += 1
            c[label + "_correct"] += int((i, j) in pred)
    print(dict(c))
    print(
        "span_F1 %.2f%% mixed_exact %.2f%% zh_false_english %.2f%%"
        % (
            200 * c["correct_spans"] / (c["true_spans"] + c["pred_spans"]),
            100 * c["mixed_exact"] / c["mixed"],
            100 * (1 - c["zh_exact"] / c["zh"]),
        )
    )
    print(
        "per-clause segmentation only (ms) p50 p95 p99",
        *[round(sorted(times)[int(q * len(times))], 4) for q in (0.5, 0.95, 0.99)],
    )


if __name__ == "__main__":
    rows = [
        json.loads(x) for x in (root / "data/examples.jsonl").read_text().splitlines()
    ]
    tr = [r for r in rows if r["split"] == "train"]
    te = [r for r in rows if r["split"] == "test"]
    vocab = {r["keys"][a:b] for r in tr for a, b in spans(r["mask"])}
    print("train/test", len(tr), len(te), "English vocab", len(vocab))
    assert not {r["keys"] for r in tr} & {r["keys"] for r in te}
    for local in [False, True]:
        weights = train(tr, vocab, local)
        model = dict(local=local, weights=weights, vocab=vocab)
        print("local ngrams:", local, "feature count:", len(weights))
        evaluate(te, model)
        if local:
            (root / "models/segmenter.json").write_text(
                json.dumps(dict(model, vocab=sorted(vocab)), sort_keys=True)
            )
