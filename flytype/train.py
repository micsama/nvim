"""MLX training with FP32 master weights, BF16 compute, and aligned EMIT loss."""

import argparse
import json
import math
import time
import numpy as np
import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
from mlx.utils import tree_flatten, tree_map
from dataset import ROOT, EMIT, FIRST_HAN, batches, units, vocabulary, read_rows
from model import FlyType, load


def inputs(data):
    ids, pairs, pos, ops, chars = data
    # Avoid the full vocabulary projection on context, ASCII and non-emission slots.
    where = np.flatnonzero(ops.ravel() == EMIT).astype("i")
    where = np.pad(
        where,
        (0, max(64, math.ceil(len(where) / 64) * 64) - len(where)),
        constant_values=-1,
    )
    return tuple(map(mx.array, (ids, pairs, pos, ops, chars, where)))


def loss(model, ids, pairs, pos, ops, chars, where):
    x, a = model.encode(ids, pairs, pos)
    valid = ops >= 0
    ce = nn.losses.cross_entropy(a.astype(mx.float32), mx.maximum(ops, 0))
    selected = mx.maximum(where, 0)
    h = model.han(x.reshape(-1, x.shape[-1])[selected])
    targets = chars.flatten()[selected] - FIRST_HAN
    active = (where >= 0) & (targets >= 0)
    hc = nn.losses.cross_entropy(h.astype(mx.float32), mx.maximum(targets, 0))
    return (ce * valid).sum() / valid.sum() + (hc * active).sum() / mx.maximum(
        active.sum(), 1
    )


def train(args, groups, chars):
    cfg = json.loads((ROOT / "configs" / f"{args.size}.json").read_text())
    if args.raw:
        cfg["bigrams"] = False
    mx.random.seed(args.seed)
    net = FlyType(**cfg)
    dtype = {"bf16": mx.bfloat16, "fp32": mx.float32}[args.precision]
    master = net.parameters()
    opt = optim.AdamW(learning_rate=args.lr, weight_decay=0.01)
    opt.init(master)
    mx.eval(master, opt.state)
    mapping = {c: i for i, c in enumerate(chars)}
    folder = (
        ROOT / "checkpoints" / (args.name or (args.size + ("-raw" if args.raw else "")))
    )
    folder.mkdir(exist_ok=True, parents=True)

    def objective(weights, *batch):
        net.update(tree_map(lambda p: p.astype(dtype), weights))
        return loss(net, *batch)

    grad = mx.value_and_grad(objective)

    # Functional weights avoid low precision Adam accumulators.
    @mx.compile
    def step(weights, state, batch):
        opt.state = state
        val, g = grad(weights, *batch)
        g, _ = optim.clip_grad_norm(g, 1.0)
        return opt.apply_gradients(g, weights), opt.state, val

    n = net.num_params()
    print(args.size, cfg, n, "parameters", mx.default_device(), flush=True)
    best = float("inf")
    history = []
    start = time.perf_counter()
    for epoch in range(args.epochs):
        tic = time.perf_counter()
        losses = []
        for data, _ in batches(
            groups["train"], mapping, args.batch, args.seed + epoch, True, args.noise
        ):
            master, state, val = step(master, opt.state, inputs(data))
            opt.state = state
            mx.eval(master, state, val)
            losses.append(val.item())
        elapsed = time.perf_counter() - tic
        net.update(tree_map(lambda p: p.astype(dtype), master))
        dev = []
        for data, _ in batches(groups["dev"], mapping, args.batch, args.seed):
            dev.append(float(loss(net, *inputs(data)).item()))
        row = dict(
            epoch=epoch + 1,
            train=float(np.mean(losses)),
            dev=float(np.mean(dev)),
            seconds=elapsed,
        )
        print(row, flush=True)
        history.append(row)
        if not math.isfinite(row["dev"]):
            raise RuntimeError("Nonfinite loss")
        if row["dev"] < best:
            best = row["dev"]
            best_epoch = epoch + 1
            arrays = {k: p.astype(mx.float16) for k, p in tree_flatten(master)}
            mx.save_safetensors(
                str(folder / "model.safetensors"), arrays, metadata={"format": "mlx"}
            )
            for name, obj in [("config", cfg), ("tokenizer", chars)]:
                (folder / f"{name}.json").write_text(
                    json.dumps(obj, ensure_ascii=False, indent=2)
                )
    duration = time.perf_counter() - start
    restored, _ = load(folder)
    assert restored.num_params() == n
    meta = dict(
        args=vars(args),
        parameters=n,
        weight_bytes=(folder / "model.safetensors").stat().st_size,
        seconds=duration,
        best_epoch=best_epoch,
        history=history,
        device=mx.device_info()["device_name"],
        rows={s: len(g) for s, g in groups.items()},
        mlx=mx.__version__,
    )
    (folder / "training.json").write_text(json.dumps(meta, indent=2))
    print("saved", folder, round(duration, 2), "s", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", default="tiny", choices=["tiny", "small", "base"])
    ap.add_argument("--name")
    ap.add_argument("--data", default="data/examples.jsonl")
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--batch", type=int, default=48)
    ap.add_argument("--lr", type=float, default=0.0006)
    ap.add_argument("--noise", type=float, default=0.18)
    ap.add_argument("--seed", type=int, default=17)
    ap.add_argument("--raw", action="store_true")
    ap.add_argument("--precision", choices=["bf16", "fp32"], default="bf16")
    args = ap.parse_args()
    rows = read_rows(ROOT / args.data)
    train(
        args,
        {s: [units(r) for r in rs] for s, rs in rows.items()},
        vocabulary(rows["train"]),
    )
