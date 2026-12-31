"""One optional edit to a Xiaohe key string. English copies are negative examples."""
from collections import Counter, defaultdict
import json
import random
import string

import numpy as np

from training.model.key_actions import ALIASES, Alphabet, OUT, RUN

LETTERS = string.ascii_lowercase
POSITIONS = {key: (i+shift, row)
             for row, (line, shift) in enumerate([("qwertyuiop", 0), ("asdfghjkl", .25), ("zxcvbnm", .75)])
             for i, key in enumerate(line)}
NEAR = {c: "".join(k for k, (a, b) in POSITIONS.items()
                   if k != c and (x-a)**2+(y-b)**2 <= 1.57)
        for c, (x, y) in POSITIONS.items()}


def examples(abc):
    letters = np.array([ord(c) if c.isascii() and c.isalpha() else 0 for c in abc.tokens], np.uint8)
    for path in [*sorted(OUT.glob("train-*.npy")), *sorted(OUT.glob("extra-*.npy")),
                 OUT/"direct-data/rows.npz", OUT/"runs/round-0.4/switch-data/rows.npz"]:
        parts = np.load(path, mmap_mode="r")
        for rows in (parts.values() if path.suffix == ".npz" else [parts]):
            han = (rows[:, 4] != 0).all(1)
            for row, start, chinese in zip(letters[rows[:, 0]], rows[:, 1, 0], han):
                raw = row[start:].tobytes().rstrip(b"\0")
                if 4 <= len(raw) <= 48 and raw.isalpha():
                    yield raw.decode().lower(), chinese


def omit(raw, rng):
    pos = rng.randrange(1, len(raw)//2-1)*2+1
    return raw[:pos]+raw[pos+1:], 1+(pos-1)*52+LETTERS.index(raw[pos])


def replace(raw, rng, codes):
    edits = []
    for j, c in enumerate(raw):
        for k in NEAR[c]:
            pair = raw[j-1]+k if j%2 else k+raw[j+1]
            if pair not in codes:
                edits.append((j, k))
    if edits:
        j, k = rng.choice(edits)
        return raw[:j]+k+raw[j+1:], 1+j*52+26+LETTERS.index(raw[j])


def validation(rng, codes):
    # Same 3,000 full inputs and corresponding final initials as the ranking probe.
    groups = defaultdict(list)
    for row in map(json.loads, (OUT.parent/"benchmark-v1/joint-dev.jsonl").open()):
        if len(row["keys"])%2 == 0:
            groups[row["group"]].append(row)
    sample = random.Random(206)
    for _, rows in sorted(groups.items()):
        for row in sample.sample(rows, 1000):
            raw = row["keys"]
            yield dict(row, group="clean")
            if all(raw[i:i+2] in codes for i in range(0, len(raw), 2)):
                if len(raw) >= 6:
                    yield dict(row, group="internal", keys=omit(raw, rng)[0], original=raw)
                typo = replace(raw, rng, codes)
                if typo:
                    yield dict(row, group="invalid", keys=typo[0], original=raw)
            yield dict(row, group="clean", keys=raw[:-1])
    for r in map(json.loads, (OUT.parent/"mixed-v1/dev.jsonl").open()):
        raw = r["raw"].lower()
        if r["group"] in ("english", "mixed", "term") and 4 <= len(raw) <= 48 and raw.isascii() and raw.isalpha():
            yield dict(group="latin", keys=raw, left="", targets=[w.lower() for w in r["targets"]])


def make_rows():
    from training.corpus.key_switch_data import held_switch_keys
    abc = Alphabet(json.loads((OUT/"table.json").read_text()))
    codes = {k for k in abc.choices if len(k) == 2} | set(ALIASES)
    rng = random.Random(206)
    held = held_switch_keys()
    RUN.mkdir(parents=True, exist_ok=True)
    with (RUN/"edit-validation.jsonl").open("w") as out:
        for case in validation(rng, codes):
            held.add(case["keys"])
            print(json.dumps(case, ensure_ascii=False), file=out)
    rows = defaultdict(bytearray)
    counts = Counter()

    def add(raw, label, kind):
        if raw in held:
            return
        width = next(n for n in (8, 16, 24, 32, 48) if n >= len(raw))
        row = np.zeros(width+1, np.int16)
        row[0] = label
        row[1:len(raw)+1] = [ord(c)-96+26*(i%2) for i, c in enumerate(raw)]
        rows[width].extend(row.tobytes())
        counts[kind] += 1

    for raw, chinese in examples(abc):
        if raw in held:
            continue
        add(raw, 0, "clean")
        if chinese and len(raw)%2 == 0 and all(raw[i:i+2] in codes for i in range(0, len(raw), 2)):
            if len(raw) >= 6 and rng.random() < .12:
                add(*omit(raw, rng), "internal")
            if rng.random() < .10:
                typo = replace(raw, rng, codes)
                if typo:
                    add(*typo, "invalid")
    print(counts, flush=True)
    return [np.frombuffer(b, np.int16).reshape(-1, w+1) for w, b in rows.items()]


def train():
    import mlx.core as mx
    import mlx.nn as nn
    from training.model import train_joint_mlx as m

    mx.set_cache_limit(512 * 1024**2)
    mx.set_memory_limit(5 * 1024**3)
    mx.random.seed(m.SEED)
    width, dilations = 96, (1, 2, 4, 8, 2, 1)
    p = {"emb": mx.random.normal((53, width))*.125,
         "out": mx.random.normal((52, width))/width**.5, "bias": mx.full((52,), -8.)}
    for i in range(len(dilations)):
        p[f"k{i}"] = mx.random.normal((width, 3, width))/(3*width)**.5
        p[f"b{i}"] = mx.zeros(width)
        p[f"g{i}"] = mx.ones(width)
        p[f"h{i}"] = mx.zeros(width)

    def loss(params, batch):
        p, keys = params["repair"], batch[:, 1:]
        mask = (keys != 0)[..., None]
        x = p["emb"][keys]*8
        for i, d in enumerate(dilations):
            y = mx.conv1d(x*mask, p[f"k{i}"], padding=d, dilation=d) + p[f"b{i}"]
            x = mx.fast.layer_norm(x+nn.relu(y), p[f"g{i}"], p[f"h{i}"], 1e-5)
        # One no-edit action, then 26 insertions and 26 substitutions per key.
        scores = mx.where(mask, mx.addmm(p["bias"], x, p["out"].T), -1e4)
        logits = mx.concatenate([mx.zeros((len(batch), 1)), scores.reshape(len(batch), -1)], 1)
        return nn.losses.cross_entropy(logits, batch[:, 0]).mean()

    m.train("key-edits", {"repair": p}, make_rows(), loss, {"repair": .003},
            tokens=16384, epochs=3, warmup=220)


if __name__ == "__main__":
    train()
