"""Full-syllable neural channel. All positions are computed in parallel."""

import argparse
import json
import time
from collections import defaultdict
import numpy as np
import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
from mlx.utils import tree_flatten, tree_map
from general.dataset import ROOT
from general.prepare_data import BASE

OUT = ROOT / "checkpoints" / "context-v1"
D = 128
DILATIONS = (1, 1, 2, 4)


def codes(key):
    return [key[i : i + 2] for i in range(0, len(key), 2)]


class Encoder(nn.Module):
    def __init__(self, nkeys, nclasses):
        super().__init__()
        self.embed = nn.Embedding(nkeys, D)
        self.mix = [nn.Linear(D * 3, D) for _ in DILATIONS]
        self.norm = [nn.LayerNorm(D) for _ in DILATIONS]
        self.head = nn.Linear(D, nclasses)

    def __call__(self, x, drop=0.0):
        valid = (x != 0)[..., None]
        h = self.embed(x) * 8 * valid
        for delta, layer, norm in zip(DILATIONS, self.mix, self.norm):
            ctx = mx.pad(h, [(0, 0), (delta, delta), (0, 0)])
            y = nn.relu(
                layer(
                    mx.concatenate(
                        [ctx[:, : -2 * delta], h, ctx[:, 2 * delta :]], axis=-1
                    )
                )
            )
            if drop:
                y = mx.where(mx.random.uniform(shape=y.shape) < drop, 0, y / (1 - drop))
            h = norm(h + y) * valid
        return self.head(h)


def dataset(social=False, personal=False, cursor=False):
    groups = defaultdict(list)
    for line in (BASE / "aligned.tsv").read_text().splitlines():
        g, k, t, *_ = line.split("\t")
        groups[g].append((k, t))
    mdn = [line.split("\t")[:2] for line in (BASE / "mdn.tsv").read_text().splitlines()]
    groups["train"] += mdn * 3
    if social:
        source = BASE.parent / "lccc"
        for line in (source / "social.tsv").read_text().splitlines():
            split, k, t, *_ = line.split("\t")
            if split == "train":
                groups["train"].append((k, t))
        for split in ("dev", "test"):
            for line in (source / (split + ".tsv")).read_text().splitlines():
                _, k, t = line.split("\t")
                groups[split].append((k, t))
    if personal:
        from general.inbox import PRIVATE, collect

        collect()
        private_rows = [
            json.loads(s) for s in (PRIVATE / "examples.jsonl").read_text().splitlines()
        ]
        examples = [
            (r["keys"], r["target"])
            for r in private_rows
            if r["kind"] in {"short", "han"}
        ]
        if not examples:
            raise SystemExit("语料箱还没有可用于全码模型的中文片段")
        groups["train"] += examples * min(8, max(1, 10000 // len(examples)))
    seen = set()
    for g in ("train", "dev", "test"):
        keys = set(k for k, t in groups[g])
        assert seen.isdisjoint(keys)
        seen.update(keys)
    buckets = defaultdict(set)
    for k, t in groups["train"]:
        for code, c in zip(codes(k), t, strict=True):
            buckets[code].add(c)
    table = {"": ""}
    table.update({k: "".join(sorted(v)) for k, v in sorted(buckets.items())})
    inputs = {v: i for i, v in enumerate(table)}
    offsets = np.cumsum([0] + list(map(len, table.values())))[:-1].tolist()
    nclasses = sum(map(len, table.values()))
    config = dict(table=table, nclasses=nclasses, width=D, dilation=DILATIONS)

    def encode(group):
        rows = np.zeros((len(group), 2, 24), np.int32)
        rows[:, 1] = -1
        for i, (k, t) in enumerate(group):
            for j, (code, c) in enumerate(zip(codes(k), t, strict=True)):
                rows[i, 0, j] = inputs.get(code, 0)
                rows[i, 1, j] = table.get(code, "").find(c)
        return rows

    batches = encode(groups["train"])
    dev = encode(groups["dev"])
    if cursor:
        # Validation loss needs aligned spans. Test replay counts all examples.
        lengths = np.array([len(t) for _, t in groups["dev"]])
        dev = dev[(dev[:, 1] >= 0).sum(1) == lengths]
    ids = np.full((len(table), max(map(len, table.values()))), -1, dtype=np.int32)
    for i, chars in enumerate(table.values()):
        ids[i, : len(chars)] = offsets[i] + np.arange(len(chars))
    ids[0, 0] = 0
    return batches, dev, mx.array(ids), config


def train(social=False, personal=False, cursor=False):
    folder = OUT.with_name("social-v1") if social else OUT
    report = "social-training.json" if social else "general-training.json"
    if personal:
        import os

        os.umask(0o077)
        folder = ROOT / "private" / "personal-v1"
    mx.random.seed(17)
    rng = np.random.default_rng(17)
    train, dev, allowed, cfg = dataset(social, personal, cursor)
    model = Encoder(len(cfg["table"]), cfg["nclasses"])
    if cursor:
        from general.windows import Windows

        assert not personal and social
        base = ROOT / "checkpoints/social-v1"
        assert json.loads((base / "config.json").read_text())["table"] == cfg["table"]
        windows = Windows(cfg, np.array(allowed))
        model.load_weights(str(base / "encoder.safetensors"))
        model.update(tree_map(lambda w: w.astype(mx.float32), model.parameters()))
        emb = model.embed.weight
        # Start a committed character near the embedding of its reading.
        lookup = np.zeros(len(windows.chars), np.int32)
        for i, row in enumerate(windows.context):
            lookup[row[row > 0] - windows.n - len(windows.initials)] = i
        extra = nn.Embedding(len(windows.initials), D).weight
        model.embed.weight = mx.concatenate([emb, extra, emb[mx.array(lookup)]])
        masks = mx.array(windows.mask)
        dev = windows.sample(dev, np.random.default_rng(27))
        folder = ROOT / "checkpoints/cursor-v2"
        report = "cursor-training.json"
    params = model.parameters()
    opt = optim.AdamW(learning_rate=0.0008 if cursor else 0.002, weight_decay=0.01)
    opt.init(params)

    def loss(p, b, drop):
        model.update(tree_map(lambda x: x.astype(mx.bfloat16), p))
        ids = b[:, 0]
        target = b[:, 1]
        valid = target >= 0
        if cursor:
            keep = allowed[mx.where(ids < windows.n, ids, 0)]
            valid = valid & (ids < windows.n)
        else:
            keep = allowed[ids]
        logits = model(ids, drop)
        sub = mx.take_along_axis(logits, mx.maximum(keep, 0), axis=-1)
        sub = mx.where(keep < 0, -1e4, sub).astype(mx.float32)
        ce = nn.losses.cross_entropy(sub, mx.where(valid, target, 0))
        if cursor:
            tail = (mx.arange(ids.shape[0]), mx.sum(ids != 0, axis=1) - 1)
            last = ids[tail]
            partial = last >= windows.n
            mask = masks[mx.maximum(last - windows.n, 0)]
            final = mx.where(mask, logits[tail], -1e4).astype(mx.float32)
            last_ce = nn.losses.cross_entropy(final, mx.maximum(target[tail], 0))
            return ((ce * valid).sum() + (last_ce * partial).sum()) / (
                valid.sum() + partial.sum()
            )
        return (ce * valid).sum() / valid.sum()

    grad = mx.value_and_grad(lambda p, b: loss(p, b, 0.15))

    def step(p, state, b):
        opt.state = state
        val, g = grad(p, b)
        return opt.apply_gradients(g, p), opt.state, val

    step = mx.compile(step, inputs=mx.random.state, outputs=mx.random.state)

    def batches(data):
        for maxlen in (8, 12, 16, 24):
            lo = {8: 0, 12: 8, 16: 12, 24: 16}[maxlen]
            length = (data[:, 0] != 0).sum(axis=1)
            bucket = data[(length > lo) & (length <= maxlen)]
            for i in range(0, len(bucket), 128):
                # Keep all non-padding positions including unknown dev keys.
                yield mx.array(bucket[i : i + 128, :, :maxlen])

    def validation(p):
        vs = []
        for i in range(0, len(dev), 128):
            batch = dev[i : i + 128]
            vs.append(
                (loss(p, mx.array(batch), 0.0).item(), int((batch[:, 1] >= 0).sum()))
            )
        return sum(v * n for v, n in vs) / sum(n for _, n in vs)

    folder.mkdir(parents=True, exist_ok=True)
    best = float("inf")
    n = sum(p.size for _, p in tree_flatten(params))
    meta = dict(
        steps=[], params=n, rows=len(train), seed=17, unique_pairs=cfg["nclasses"]
    )
    if cursor:
        meta.update(
            warm_start="social-v1", dev_rows=len(dev), windows_per_epoch=len(train)
        )
    print("training", meta, flush=True)
    start = time.perf_counter()
    for epoch in range(8):
        if cursor:
            batch_data = windows.sample(train, rng)
            rng.shuffle(batch_data)
            opt.learning_rate = [
                0.0008,
                0.0008,
                0.0006,
                0.0006,
                0.0004,
                0.0004,
                0.0002,
                0.0002,
            ][epoch]
        else:
            rng.shuffle(train)
            batch_data = train
        if not cursor and epoch >= 4:
            opt.learning_rate = 0.001 if epoch < 6 else 0.0004
        losses = []
        batches_list = list(batches(batch_data))
        rng.shuffle(batches_list)
        for idx, b in enumerate(batches_list):
            params, state, val = step(params, opt.state, b)
            opt.state = state
            mx.eval(params, state, val)
            losses.append(val.item())
        val = validation(params)
        meta["steps"].append(
            dict(
                epoch=epoch + 1,
                train=float(np.mean(losses)),
                dev=val,
                seconds=time.perf_counter() - start,
            )
        )
        print(meta["steps"][-1], flush=True)
        if val < best:
            best = val
            meta["best_epoch"] = epoch + 1
            mx.save_safetensors(
                str(folder / "encoder.safetensors"),
                {k: p.astype(mx.float16) for k, p in tree_flatten(params)},
            )
            (folder / "config.json").write_text(json.dumps(cfg, ensure_ascii=False))
        (folder / "training.json").write_text(json.dumps(meta, indent=2))
        if not personal:
            (ROOT / "results" / report).write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--social", action="store_true")
    parser.add_argument(
        "--personal",
        action="store_true",
        help="Explicitly include this Mac's text inbox, write only to private/",
    )
    parser.add_argument(
        "--cursor",
        action="store_true",
        help="Train with committed context and partial final codes from social-v1",
    )
    args = parser.parse_args()
    if args.personal and args.cursor:
        parser.error("--cursor uses the frozen public social-v1 vocabulary")
    train(args.social or args.personal or args.cursor, args.personal, args.cursor)
