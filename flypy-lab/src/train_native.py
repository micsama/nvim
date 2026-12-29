"""From-scratch conditional Hanzi choice prototype. Only uses NumPy and pypinyin."""

import numpy as np, json
from time import perf_counter, perf_counter_ns
from collections import defaultdict, Counter
from check import documents, root

outdir = root / "models"


def data():
    rows = [
        json.loads(line)
        for line in (root / "data/examples.jsonl").read_text().splitlines()
    ]
    train = [r for r in rows if r["split"] == "train"]
    dev = [r for r in rows if r["split"] == "test"]
    test = documents(rows)

    def pairs(r):
        return [
            (word, key)
            for word, key in r["alignment"]
            if len(word) == 1 and "一" <= word <= "鿿"
        ]

    def pure(rows):
        return [pairs(r) for r in rows if "E" not in r["mask"]]

    tr, dv, te = map(pure, (train, dev, test))
    freq = defaultdict(Counter)
    for s in tr:
        for c, k in s:
            freq[k][c] += 1
    vocab = {c: i for i, c in enumerate(sorted({c for k in freq for c in freq[k]}), 2)}
    codes = {k: i for i, k in enumerate(sorted(freq), 2)}
    size = max(map(len, freq.values()))
    cand = np.zeros((len(codes) + 2, size), dtype="i")
    prior = np.zeros_like(cand, dtype="f")
    for k, i in codes.items():
        for j, (c, n) in enumerate(freq[k].most_common()):
            cand[i, j] = vocab[c]
            prior[i, j] = np.log(n + 0.1)

    def encode(seqs):
        rows = []
        total = 0
        missing = 0
        unique = 0
        for s in seqs:
            chars = [0] * 8 + [vocab.get(c, 1) for c, k in s]
            keys = [0] * 8 + [codes.get(k, 1) for c, k in s] + [0] * 3
            for i, (c, k) in enumerate(s):
                total += 1
                if k not in freq or c not in freq[k]:
                    missing += 1
                    continue
                if len(freq[k]) == 1:
                    unique += 1
                    continue
                y = np.flatnonzero(cand[codes[k]] == vocab[c])[0]
                rows.append(chars[i : i + 8] + keys[i : i + 12] + [y])
        d = np.array(rows, dtype="i")
        print(
            "pure zh total",
            total,
            "gold missing",
            missing,
            "single choice",
            unique,
            "ambiguous and covered",
            len(d),
            "freq acc",
            round(float((d[:, -1] == 0).mean()), 4),
        )
        return d

    sets = [encode(s) for s in (tr, dv, te)]
    meta = dict(chars=vocab, codes=codes)
    return sets, cand, prior, meta


def init(meta, seed=12):
    rng = np.random.default_rng(seed)

    def rand(n, m, s):
        return rng.normal(0, s, size=(n, m)).astype("f")

    n = len(meta["chars"]) + 2
    k = len(meta["codes"]) + 2
    return dict(
        L=rand(n, 32, 0.15),
        K=rand(k, 32, 0.15),
        Wl=rand(256, 96, 0.085),
        Wk=rand(128, 96, 0.115),
        B=np.zeros(96, "f"),
        E=rand(n, 96, 0.06),
    )


def forward(p, cand, prior, x, mode, back=False):
    # Same 4 current / future key pairs across variants. The left branch sees either
    # 8 earlier raw key pairs, the previous 8 committed characters or all padding.
    n = len(x)
    left = x[:, :8] if mode == "context" else x[:, 8:16]
    if mode == "current":
        left = np.zeros_like(left)
    ll = "L" if mode == "context" else "K"
    right = x[:, 16:20]
    idx = right[:, 0]
    options = cand[idx]
    L = p[ll][left].reshape(n, -1)
    K = p["K"][right].reshape(n, -1)
    h = np.tanh(L @ p["Wl"] + K @ p["Wk"] + p["B"])
    out = p["E"][options]
    score = np.einsum("nd,ncd->nc", h, out) + prior[idx]
    score[options == 0] = -1e9
    if not back:
        return score
    ds = np.exp(score - score.max(1, keepdims=True))
    ds /= ds.sum(1, keepdims=True)
    ds[np.arange(n), x[:, -1]] -= 1
    ds /= n
    dh = np.einsum("nc,ncd->nd", ds, out) * (1 - h * h)
    g = dict(Wl=L.T @ dh, Wk=K.T @ dh, B=dh.sum(0))
    for k in ("E", "L", "K"):
        g[k] = np.zeros_like(p[k])
    # Sum repeated rows without constructing a vocabulary-wide softmax.
    for name, ids, values in [
        ("E", options, ds[:, :, None] * h[:, None, :]),
        (ll, left, dh @ p["Wl"].T),
        ("K", right, dh @ p["Wk"].T),
    ]:
        flat = ids.ravel()
        v = values.reshape(len(flat), -1)
        valid = flat != 0
        np.add.at(g[name], flat[valid], v[valid])
    return g


def fit(sets, cand, prior, meta, mode):
    tr, dv, te = sets
    p = init(meta)
    rng = np.random.default_rng(12)
    print(
        mode, "params", sum(v.size for v in p.values()), "shape", cand.shape, flush=True
    )
    m = {k: np.zeros_like(v) for k, v in p.items()}
    v = {k: np.zeros_like(w) for k, w in p.items()}

    def predict(d):
        return np.concatenate(
            [
                forward(p, cand, prior, d[i : i + 256], mode).argmax(1)
                for i in range(0, len(d), 256)
            ]
        )

    step = 0
    best = -1
    start = perf_counter()
    for epoch in range(8):
        order = rng.permutation(len(tr))
        for i in range(0, len(tr), 256):
            x = tr[order[i : i + 256]]
            g = forward(p, cand, prior, x, mode, True)
            step += 1
            lr = 0.003 * np.sqrt(1 - 0.999**step) / (1 - 0.9**step)
            for k in p:
                m[k] = 0.9 * m[k] + 0.1 * g[k]
                v[k] = 0.999 * v[k] + 0.001 * g[k] * g[k]
                p[k] -= lr * m[k] / (np.sqrt(v[k]) + 1e-8)
        score = (predict(dv) == dv[:, -1]).mean()
        if score > best:
            best = score
            chosen = {k: w.copy() for k, w in p.items()}
            it = epoch + 1
    p = chosen
    acc = (predict(te) == te[:, -1]).mean()
    print(
        "best epoch",
        it,
        "dev %.4f test %.4f elapsed %.2f" % (best, acc, perf_counter() - start),
        flush=True,
    )
    if mode == "context":
        np.savez(outdir / "native.npz", **p, cand=cand, prior=prior)
        (outdir / "native-map.json").write_text(json.dumps(meta, ensure_ascii=False))
        times = []
        for i in range(1500):
            row = te[i : i + 1]
            t = perf_counter_ns()
            forward(p, cand, prior, row, mode)
            times.append((perf_counter_ns() - t) / 1e6)
        print("one decision warm ms p50 p95 p99", np.percentile(times, [50, 95, 99]))


if __name__ == "__main__":
    d = data()
    for mode in ["current", "keys", "context"]:
        fit(*d, mode)
