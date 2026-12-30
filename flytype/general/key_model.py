"""Offline raw-key experiment. A bidirectional encoder with a monotone GRU decoder."""
import argparse
from dataclasses import dataclass
import json
import math
import time

import numpy as np
from safetensors.torch import load_file, save_file
import torch
from torch import nn
from torch.nn import functional as F

from general.key_actions import Alphabet, OUT, PAD, START, COPY


@dataclass
class Path:
    text: str = ""
    ends: tuple = ()
    scores: tuple = ()
    state: torch.Tensor | None = None

    @property
    def score(self):
        return sum(self.scores)


class KeyModel(nn.Module):
    def __init__(self, abc, width=192, layers=4, *, joint=False):
        super().__init__()
        self.abc = abc
        self.embed = nn.Embedding(len(abc.tokens), width, padding_idx=PAD)
        self.position = nn.Embedding(97, width)
        self.layers = nn.ModuleList(
            nn.TransformerEncoderLayer(width, 4, 3*width, dropout=.1,
                                       batch_first=True, norm_first=True)
            for _ in range(layers))
        self.norm = nn.LayerNorm(width)
        self.history = nn.GRU(2*width, width, batch_first=True)
        self.out = nn.Linear(width, len(abc.tokens))
        self.register_buffer("legal", torch.from_numpy(abc.legal()), persistent=False)

        self.evidence = None
        self.joint = None
        if joint:
            # Match the warm start exactly, then learn a code-conditioned residual.
            self.reading = nn.Embedding(len(abc.choices), width)
            self.joint = nn.Sequential(nn.Linear(width*3, width*2), nn.SiLU(),
                                       nn.Linear(width*2, width))
            nn.init.zeros_(self.joint[-1].weight)
            nn.init.zeros_(self.joint[-1].bias)

    def encode(self, ids):
        x = self.embed(ids) + self.position(torch.arange(ids.shape[1], device=ids.device))
        pad = ids.eq(PAD)
        for layer in self.layers:
            x = layer(x, src_key_padding_mask=pad)
        return self.norm(x)

    def decode(self, keys, prev, codes, state=None, hints=None):
        y, state = self.history(torch.cat([keys, self.embed(prev)], dim=-1), state)
        hidden = keys + y
        if self.joint is not None:
            hidden = hidden + self.joint(torch.cat([keys, y, self.reading(codes)], dim=-1))
        logits = self.out(hidden)
        legal = self.legal[codes]
        scores = logits.gather(-1, legal.clamp_min(0)).masked_fill(legal < 0, -torch.inf)
        scores = scores.float()
        if hints is not None:
            scores = self.evidence(hidden, scores, prev, codes, *hints)
        return scores, state

    def forward(self, batch):
        ids, pos, prev, codes, labels = batch[:, :5].long().unbind(1)
        encoded = self.encode(ids)
        keys = encoded[torch.arange(len(ids), device=ids.device)[:, None], pos]
        hints = None
        if self.evidence is not None:
            hints = (self.evidence.following(ids).gather(1, pos), batch[:, 5].gather(1, pos))
        scores, _ = self.decode(keys, prev, codes, hints=hints)
        return F.cross_entropy(scores.flatten(0, 1), labels.flatten())

    @torch.no_grad()
    def search(self, left, raw, beam=4):
        """Compete at equal consumed offsets, even when output lengths differ."""
        if not raw:
            return []
        device = self.legal.device
        ids = torch.tensor([self.abc.input(left, raw)], device=device)
        features = self.encode(ids)[:, -len(raw):]
        hints = None
        if self.evidence is not None:
            following = self.evidence.following(ids)[:, -len(raw):]
            hits = self.evidence.lex.english(raw)
        paths = [[] for _ in range(len(raw)+1)]
        paths[0].append(Path())
        for i, key in enumerate(raw):
            current = sorted(paths[i], key=lambda p: -p.score)[:beam]
            if not current:
                continue
            prev = torch.tensor([[self.abc.ids[p.text[-1]] if i else START] for p in current],
                                device=device)
            codes = torch.full_like(prev, self.abc.code(raw, i))
            state = torch.cat([p.state for p in current], dim=1) if i else None
            if self.evidence is not None:
                hints = (following[:, i:i+1].expand_as(prev), torch.full_like(prev, hits[i]))
            logits, states = self.decode(features[:, i:i+1].expand(len(current), -1, -1),
                                         prev, codes, state, hints)
            lp = logits[:, 0].log_softmax(-1)
            # Keep copy separately. A two-key action competes in a different bucket.
            scores, slots = lp[:, 1:].topk(min(beam, lp.shape[-1]-1))
            for j, path in enumerate(current):
                def emit(c, width, score):
                    end = i + width
                    paths[end].append(Path(path.text+c, path.ends+(end,), path.scores+(score,),
                                           states[:, j:j+1]))
                emit(key, 1, lp[j, COPY].item())
                for value, slot in zip(scores[j].tolist(), slots[j].tolist()):
                    if math.isfinite(value):
                        code = raw[i:i+2]
                        emit(self.abc.choices[code][slot], len(code), value)
        return sorted(paths[-1], key=lambda p: -p.score)[:beam]


def data(split, words):
    result = []
    for path in sorted(OUT.glob(split+"-*.npy")):
        rows = np.load(path)
        if words:
            hits = np.load(OUT / ("hits-"+path.name))
            rows = np.concatenate([rows, hits[:, None]], axis=1)
        result.append(torch.from_numpy(rows).cuda())
    return result


def directory(run):
    return OUT if run == "base" else OUT / run


RUNS = ("base", "extra", "joint", "words")


def make_model(run, warm=False):
    from general.key_prior import WordEvidence

    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    model = KeyModel(abc, joint=run in ("joint", "words"))
    if run == "words":
        model.evidence = WordEvidence(abc, 192)
    if warm and run != "base":
        parent = "joint" if run == "words" else "base"
        weights = load_file(directory(parent) / "model.safetensors")
        missing, extra = model.load_state_dict(weights, strict=False)
        assert not extra and all(k.startswith(("reading.", "joint.", "evidence.")) for k in missing)
    elif not warm:
        model.load_state_dict(load_file(directory(run) / "model.safetensors"))
    return model


def train(model, epochs, batch_size, run):
    dest = directory(run)
    dest.mkdir(exist_ok=True)
    words = run == "words"
    train_rows, dev = data("train", words), data("dev", words)
    if run != "base":
        train_rows += data("extra", words)
    lr = .0005 if run == "base" else (.00008 if words else .00025)
    params = model.parameters()
    if words:
        params = [dict(params=[v for k,v in model.named_parameters() if not k.startswith("evidence.")]),
                  dict(params=model.evidence.parameters())]
    opt = torch.optim.AdamW(params, lr=lr, fused=True)
    rng = np.random.default_rng(17)
    batches = []
    for rows in train_rows:
        size = min(batch_size, (8192 if run == "base" else 16384) // rows.shape[-1])
        batches.extend((rows, i, size) for i in range(0, len(rows), size))
    print("parameters", sum(x.numel() for x in model.parameters()),
          "samples", sum(map(len, train_rows)), "steps/epoch", len(batches), flush=True)
    torch.manual_seed(17)
    step = 0
    best = math.inf
    start = time.monotonic()
    for epoch in range(1, epochs+1):
        model.train()
        order = {id(t): torch.randperm(len(t), device=t.device) for t in train_rows}
        rng.shuffle(batches)
        for rows, i, n in batches:
            batch = rows[order[id(rows)][i:i+n]]
            step += 1
            opt.param_groups[0]["lr"] = lr * min(step/150, 1.) * (
                .6 + .4*math.cos(math.pi*step/(len(batches)*epochs)))
            if words:
                opt.param_groups[1]["lr"] = 10 * opt.param_groups[0]["lr"]
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                loss = model(batch)
            loss.backward()
            norm = nn.utils.clip_grad_norm_(model.parameters(), 1.)
            opt.step()
            if step == 1 or step % 250 == 0:
                print(step, "loss", loss.item(), "grad", norm.item(),
                      "seconds", round(time.monotonic()-start, 1), flush=True)
                if not math.isfinite(norm.item()):
                    raise ValueError("non-finite gradient")
        model.eval()
        total = count = 0
        with torch.no_grad():
            for rows in dev:
                for batch in rows.split(128):
                    tokens = batch[:, 4].ne(-100).sum().item()
                    total += tokens * model(batch).item()
                    count += tokens
        value = total / count
        print("epoch", epoch, "dev action loss", value, flush=True)
        if value < best:
            best = value
            save_file(model.state_dict(), dest / "model.safetensors")
            (dest / "training.json").write_text(json.dumps(dict(
                run=run, epoch=epoch, dev_loss=value, batch_size=batch_size, seed=17, steps=step)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", choices=RUNS, default="base")
    parser.add_argument("--epochs", type=int)
    parser.add_argument("--batch", type=int, default=512)
    parser.add_argument("--left", default="")
    parser.add_argument("keys", nargs="*")
    args = parser.parse_args()
    torch.manual_seed(17)
    torch.set_num_threads(1)
    model = make_model(args.run, warm=bool(args.epochs))
    if args.epochs:
        train(model.cuda(), args.epochs, args.batch, args.run)
    if args.keys:
        model.cpu().eval()
        model.load_state_dict(load_file(directory(args.run) / "model.safetensors"))
        for raw in args.keys:
            print(raw, [(p.text, p.ends, round(p.score, 3)) for p in model.search(args.left, raw)])


if __name__ == "__main__":
    main()
