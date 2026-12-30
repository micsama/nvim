"""Full-syllable neural channel. All positions are computed in parallel."""

import argparse
import json
import time
import numpy as np
import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
from mlx.utils import tree_flatten, tree_map
from general.dataset import ROOT
from general.train_data import (ADAPT, BALANCED, BASE, CHUNKED, GLOBAL, LIBRARY, MODERN,
                                SCALE, codes, encode_rows, length_batches, modern_chunks)

OUT = ROOT / "checkpoints" / "context-v1"
D = 128
DILATIONS = (1, 1, 2, 4)


class Encoder(nn.Module):
    def __init__(self, nkeys, nclasses):
        super().__init__()
        self.embed = nn.Embedding(nkeys, D)
        self.mix = [nn.Linear(D * 3, D) for _ in DILATIONS]
        self.norm = [nn.LayerNorm(D) for _ in DILATIONS]
        self.head = nn.Linear(D, nclasses)

    def encode(self, x, drop=0.0):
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
        return h

    def __call__(self, x, drop=0.0):
        return self.head(self.encode(x, drop))


class ContextEncoder(Encoder):
    """Preserve the trained local path and learn a global residual."""
    def __init__(self,nkeys,cfg):
        super().__init__(nkeys,cfg["nclasses"])
        c=cfg["transformer"]
        self.up=nn.Linear(D,c["width"])
        self.blocks=nn.TransformerEncoder(c["layers"],c["width"],c["heads"],c["ffn"])
        self.down=nn.Linear(c["width"],D)
        self.down.weight=self.down.weight*.01
        self.down.bias=mx.zeros_like(self.down.bias)

    def states(self,x,drop=0.0):
        h=self.encode(x,drop)
        mask=mx.where(x[:,None,None,:]!=0,0.,-1e4).astype(h.dtype)
        y=self.blocks(self.up(h),mask)
        return h+self.down(y)

    def __call__(self,x,drop=0.0):
        return self.head(self.states(x,drop))


def dataset(social=False, personal=False, cursor=False, trial=False, expanded=False, core=None,
            lccc_indices=None):
    rows, dev, ids, config = encode_rows(D, DILATIONS, social, personal, cursor, trial,
                                         expanded, core, lccc_indices)
    return rows, dev, mx.array(ids), config


def adaptation(train, cfg, variant):
    table = cfg["table"]
    inputs = {code: i for i, code in enumerate(table)}
    data = (ROOT / "data/corpus/community.tsv").read_text().splitlines()
    rng = np.random.default_rng(71)
    n = len(data)
    rows = train[rng.choice(len(train), 2*n, replace=False)]
    if variant != "control":
        rows[n:, 0] = 0
        rows[n:, 1] = -1
        for row, line in zip(rows[n:], data):
            _, keys, text = line.split("\t")
            for j, (key, char) in enumerate(zip(codes(keys), text, strict=True)):
                row[0, j] = inputs[key]
                row[1, j] = table[key].index(char)
    return rows


def train(social=False, personal=False, cursor=False, trial=False, expanded=False):
    paired = expanded == "modern-pairs"
    folder = OUT.with_name("social-v1") if social else OUT
    report = "social-training.json" if social else "general-training.json"
    if personal:
        import os

        os.umask(0o077)
        folder = ROOT / "private" / "personal-v1"
    mx.random.seed(17)
    rng = np.random.default_rng(17)
    core = [] if expanded == "staged" else None
    train, dev, allowed, cfg = dataset(social, personal, cursor, trial, expanded, core)
    model = Encoder(len(cfg["table"]), cfg["nclasses"])
    if cursor:
        from general.windows import Windows

        assert not personal and social
        base = ROOT / "checkpoints/social-v1"
        windows = Windows(cfg, np.array(allowed))
        if expanded in GLOBAL:
            width = 512 if expanded in ("global-large","balanced-large") else 256
            cfg["transformer"]=dict(width=width,layers=4,heads=width//64,ffn=3*width)
            base = ROOT / "private" / {
                "balanced": "cursor-global-small", "balanced-large": "cursor-global-large",
            }.get(expanded, "cursor-wide")
            if expanded in MODERN:
                base = ROOT / "private/cursor-balanced"
            if expanded in SCALE:
                from general.scale import blocks
                base = ROOT / "private/cursor-balanced"
                if expanded in LIBRARY:
                    if expanded == "library":
                        base = ROOT / "private/cursor-scale"
                    extra = blocks(cfg, ("textbooks", "phrases"))
                    # Tatoeba is the first block in dataset(), in original order.
                    n = sum(line.startswith("train\t") for line in (BASE / "aligned.tsv").open())
                    train = train[:n]
                else:
                    extra = blocks(cfg)
            if expanded in ADAPT:
                base = ROOT / "private/cursor-balanced"
                train = adaptation(train, cfg, expanded.removeprefix("adapt-"))
            old=json.loads((base/"config.json").read_text())
            assert all(old[k]==cfg[k] for k in ("table","context_chars","initials","width","dilation"))
            model=ContextEncoder(windows.n+len(windows.initials)+len(windows.chars),cfg)
            model.load_weights(str(base/"encoder.safetensors"),strict=False)
            model.update(tree_map(lambda w:w.astype(mx.float32),model.parameters()))
        elif expanded:
            from general.expand import transfer
            model.embed = nn.Embedding(windows.n + len(windows.initials) + len(windows.chars), D)
            transfer(model, cfg)
        else:
            assert json.loads((base / "config.json").read_text())["table"] == cfg["table"]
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
        if trial:
            model.load_weights(str(ROOT / "checkpoints/cursor-v2/encoder.safetensors"))
            model.update(tree_map(lambda w: w.astype(mx.float32), model.parameters()))
            checks = {k: windows.sample(v, np.random.default_rng(27)) for k, v in dev.items()}
            dev = checks["original"]
        else:
            dev = windows.sample(dev, np.random.default_rng(27))
        folder = ROOT / "checkpoints/cursor-v2"
        report = "cursor-training.json"
    if trial:
        folder = ROOT / "private/cursor-trial"
    if expanded:
        folder = ROOT / "private" / ("cursor-expanded" if expanded is True else "cursor-" + expanded)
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

    def step_raw(p, state, b):
        opt.state = state
        val, g = grad(p, b)
        return opt.apply_gradients(g, p), opt.state, val

    step = mx.compile(step_raw, inputs=mx.random.state, outputs=mx.random.state)

    def validation(p, dev=dev):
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
            warm_start="cursor-v2" if expanded else "social-v1", dev_rows=len(dev),
            windows_per_epoch=len(train) * (2 if paired else 1)
        )
    if "transformer" in cfg:
        meta.update(warm_start=base.name, transformer=cfg["transformer"])
    if trial:
        meta.update(warm_start="cursor-v2", replay=16000,
                    validation_rows={k: len(v) for k, v in checks.items()},
                    baseline={k: validation(params, v) for k, v in checks.items()})
    if expanded in SCALE:
        meta.pop("windows_per_epoch")
        meta["supplement"] = {k: len(v) for k, v in extra.items()}
        meta["rows"] += sum(meta["supplement"].values())
    print("training", meta, flush=True)
    start = time.perf_counter()
    if core is not None:
        core_data = train[core]
        meta.update(core_rows=len(core), width=D, dilation=list(DILATIONS))
    epochs = 1 if "transformer" in cfg else 3 if core is not None else 2 if trial or expanded else 8
    if expanded in BALANCED:
        epochs = 3
    if expanded in ADAPT or expanded in SCALE:
        epochs = 3 if expanded in LIBRARY else 2
    for epoch in range(epochs):
        if core is not None:
            if epoch == 1:
                best = float("inf")
                train = core_data
                opt = optim.AdamW(learning_rate=0.00015, weight_decay=0.01)
                opt.init(params)
                step = mx.compile(step_raw, inputs=mx.random.state, outputs=mx.random.state)
            opt.learning_rate = [0.0003,0.00015,0.00007][epoch]
            stage = "pretrain" if epoch == 0 else "posttrain"
            print(stage, len(train), flush=True)
        elif expanded in LIBRARY:
            from general.scale import library_chunks
            opt.learning_rate = [4e-5, 3e-5, 2e-5][epoch]
            chunks = library_chunks(train, extra, windows, rng, sum(DILATIONS), epoch)
        elif expanded == "scale":
            from general.scale import epoch_chunks
            opt.learning_rate = [4e-5, 3e-5][epoch]
            chunks = epoch_chunks(train, extra, windows, rng, sum(DILATIONS), epoch)
        elif expanded in MODERN:
            # Cover the original and additional public rows once at a low learning rate.
            opt.learning_rate = 4e-5
            chunks = modern_chunks(train, windows, rng, sum(DILATIONS), expanded)
        elif cursor:
            batch_data = windows.sample(train, rng)
            rng.shuffle(batch_data)
            opt.learning_rate = 0.0001 if trial or "transformer" in cfg else 0.0003 if expanded else [
                0.0008,
                0.0008,
                0.0006,
                0.0006,
                0.0004,
                0.0004,
                0.0002,
                0.0002,
            ][epoch]
            if expanded in BALANCED:
                opt.learning_rate = [0.00008, 0.00005, 0.000025][epoch]
            if expanded in ADAPT:
                opt.learning_rate = [0.00004, 0.00002][epoch]
        else:
            rng.shuffle(train)
            batch_data = train
        if not cursor and epoch >= 4:
            opt.learning_rate = 0.001 if epoch < 6 else 0.0004
        losses = []
        if core is not None:
            rng.shuffle(train)
            chunks = (windows.sample(train[i:i+65536],rng) for i in range(0,len(train),65536))
        elif expanded not in CHUNKED:
            chunks = (batch_data,)
        processed = 0
        for chunk in chunks:
            batches_list = [mx.array(b) for b in length_batches(chunk, expanded)]
            rng.shuffle(batches_list)
            for b in batches_list:
                params, state, val = step(params, opt.state, b)
                opt.state = state
                mx.eval(params, state, val)
                losses.append(val.item())
                if "transformer" in cfg and len(losses)%500==0:
                    current = len(losses)
                    total = len(batches_list) if expanded not in CHUNKED else processed + len(chunk)
                    label = "through rows" if expanded in CHUNKED else "of steps"
                    print(current, label, total, float(np.mean(losses[-500:])),
                          round(time.perf_counter()-start), flush=True)
            processed += len(chunk)
            if core is not None:
                print(stage,processed,round(time.perf_counter()-start,1),flush=True)
        val = validation(params)
        meta["steps"].append(
            dict(
                epoch=epoch + 1,
                learning_rate=float(opt.learning_rate.item()),
                train=float(np.mean(losses)),
                dev=val,
                seconds=time.perf_counter() - start,
            )
        )
        if expanded in CHUNKED:
            meta["steps"][-1]["windows"] = processed
        if core is not None:
            meta["steps"][-1].update(stage=stage,rows=len(train))
        if trial:
            meta["steps"][-1]["validation"] = {k: validation(params, v) for k, v in checks.items()}
        print(meta["steps"][-1], flush=True)
        if val < best:
            best = val
            meta["best_epoch"] = epoch + 1
            dest = folder / stage if core is not None else folder
            dest.mkdir(exist_ok=True)
            mx.save_safetensors(
                str(dest / "encoder.safetensors"),
                {k: p.astype(mx.float16) for k, p in tree_flatten(params)},
            )
            (dest / "config.json").write_text(json.dumps(cfg, ensure_ascii=False))
        (folder / "training.json").write_text(json.dumps(meta, indent=2))
        if not personal and not trial and not expanded:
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
    parser.add_argument("--trial", action="store_true", help="small cursor-v2 mixed-data trial")
    parser.add_argument("--expanded", action="store_true", help="transfer cursor-v2 to expanded public vocabulary")
    parser.add_argument("--experiment", choices=["more","wide","long","staged",*GLOBAL])
    args = parser.parse_args()
    if args.experiment:
        args.expanded = args.experiment
        if args.experiment in ("wide", "staged", *GLOBAL):
            D = 256
        if args.experiment == "long":
            DILATIONS = (1,1,2,4,8)
    if args.expanded and args.trial:
        parser.error("choose one experiment")
    if args.trial or args.expanded:
        args.cursor = True
    if args.personal and args.cursor:
        parser.error("--cursor uses the frozen public social-v1 vocabulary")
    train(args.social or args.personal or args.cursor, args.personal, args.cursor, args.trial, args.expanded)
