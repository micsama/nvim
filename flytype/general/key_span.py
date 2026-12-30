"""Contextual word scores on top of the frozen parallel IME. No autoregressive state."""
from collections import defaultdict
import json
import math
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import load_file, save_file

from general.key_actions import OUT
from general.key_model import data
from general.key_refine import load_refiner
from general.key_switch import load_encoder

DIR = OUT / "span-large"
LIMIT = 12


def vocabulary(abc, lex):
    # One code pair may have homophones. Keep full and final-half entries separate.
    groups = defaultdict(dict)
    for text, raw, freq in lex.pairs:
        a, b = text
        first = raw[:2]
        if a not in abc.choices.get(first, ""):
            continue
        for second in (raw[2:], raw[2:3]):
            if b in abc.choices.get(second, ""):
                slots = abc.choices[first].index(a)+2, abc.choices[second].index(b)+2
                group = groups[abc.index[first], abc.index[second]]
                group[slots] = max(group.get(slots, 0), freq)
    index = np.zeros((len(abc.index), len(abc.index)), np.int32)
    entries = np.zeros((len(groups)+1, LIMIT, 3), np.int16)
    for i, (key, group) in enumerate(groups.items(), 1):
        index[key] = i
        for j, ((a,b), freq) in enumerate(sorted(group.items(), key=lambda x:-x[1])[:LIMIT]):
            entries[i,j] = a, b, round(math.log1p(freq)*100)
    return torch.from_numpy(index), torch.from_numpy(entries)


class SpanHead(nn.Module):
    def __init__(self, d):
        super().__init__()
        self.query = nn.Linear(2*d, 64)
        self.key = nn.Linear(d, 64, bias=False)
        self.score = nn.Sequential(nn.Linear(132, 48), nn.SiLU(), nn.Linear(48, 1))
        # At initialization every word has exactly the old path score.
        nn.init.zeros_(self.score[-1].weight)
        nn.init.zeros_(self.score[-1].bias)

    def forward(self, hidden, emb, a, b, freq, lp, rp):
        query = self.query(torch.cat([hidden[:,:-2],hidden[:,2:]], -1)).unsqueeze(2)
        key = self.key(emb)
        ka, kb = key[a], key[b]
        cues = torch.cat((query*(ka+kb), ka*kb), -1)
        f = freq.float()/100
        stats = torch.stack([f/10, (f-f.amax(-1,keepdim=True))/5,
                             lp.clamp_min(-15)/5, rp.clamp_min(-15)/5], -1)
        y = self.score(torch.cat([cues,stats], -1)).squeeze(-1).float()
        return 6*torch.tanh(y/6)


class SpanModel(nn.Module):
    def __init__(self, *, encoder=None):
        super().__init__()
        self.frozen = load_refiner("large").requires_grad_(False)
        if encoder:
            load_encoder(self.frozen.base, encoder)
        self.abc = self.frozen.abc
        index, entries = vocabulary(self.abc, self.frozen.head.words.lex)
        self.register_buffer("index", index, persistent=False)
        self.register_buffer("entries", entries, persistent=False)
        emb = self.frozen.base.out.weight.detach()
        self.register_buffer("emb", F.layer_norm(emb, (emb.shape[-1],)), persistent=False)
        self.head = SpanHead(emb.shape[-1])

    def predict(self, ids, hits):
        active, code = self.frozen.layout(ids)
        logits, hidden = self.frozen.head(self.frozen.base, ids, active, code, hits, with_hidden=True)
        scores = logits.log_softmax(-1)
        entries = self.entries[self.index[code[:,:-2],code[:,2:]]]
        a, b, freq = entries.long().unbind(-1)
        # Both characters are scored at the same time. The second one can end on a half-code.
        lp = scores[:,:-2].gather(-1, a) + scores[:,1:-1,1,None]
        cont = F.pad(torch.where(active, scores[:,:,1], 0.), (0,1))
        rp = scores[:,2:].gather(-1, b) + cont[:,3:,None]
        legal = self.frozen.base.legal
        u = legal[code[:,:-2]].gather(-1,a)
        v = legal[code[:,2:]].gather(-1,b)
        delta = self.head(hidden, self.emb, u, v, freq, lp, rp)
        return scores, a, b, freq, lp+rp, delta

    def forward(self, batch):
        ids, _, _, truth = self.frozen.base.targets(batch[:,:5])
        _, a, b, freq, base, delta = self.predict(ids, batch[:,5].long())
        # All competing word events at a key start are mutually exclusive.
        # Remaining probability covers other characters and English copies.
        matched = (a == truth[:,:-2,None]) & (b == truth[:,2:,None]) & (freq > 0)
        labels = torch.where(matched.any(-1), matched.long().argmax(-1)+1, 0)
        base = base.masked_fill(freq == 0, -torch.inf)
        other = (1. - base.exp().sum(-1, keepdim=True)).clamp_min(1e-6).log()
        logits = torch.cat([other, base+delta], -1)
        valid = freq[...,0] > 0
        loss = F.cross_entropy(logits.flatten(0,1), labels.masked_fill(~valid, -100).flatten(),
                               reduction="sum")
        return loss, valid.sum()


def train(model):
    DIR.mkdir(exist_ok=True)
    model.cuda()
    rows = data("train", True) + data("extra", True)
    dev = data("dev", True)
    rng = np.random.default_rng(17)
    batches = []
    for r in rows:
        size = min(1024, 16384//r.size(-1))
        order = torch.randperm(len(r), device=r.device)
        batches.extend((r, sub) for sub in order.split(size))
    rng.shuffle(batches)
    opt = torch.optim.AdamW(model.head.parameters(), lr=.001, fused=True)
    start = time.monotonic()
    print("trainable", sum(p.numel() for p in model.head.parameters()), "steps", len(batches),
          "windows", sum(map(len, rows)), flush=True)
    for step, (r, sub) in enumerate(batches,1):
        opt.param_groups[0]["lr"] = .001 * min(1.,step/80)*(.6+.4*math.cos(math.pi*step/len(batches)))
        opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            total, count = model(r[sub])
            loss = total/count.clamp_min(1)
        loss.backward()
        norm = nn.utils.clip_grad_norm_(model.head.parameters(), 1.)
        opt.step()
        if step == 1 or step%250 == 0:
            print(step, loss.item(), norm.item(), round(time.monotonic()-start,1), flush=True)
            if not math.isfinite(norm.item()):
                raise ValueError("non-finite gradient")
    model.eval()
    total = count = 0
    with torch.no_grad():
        for r in dev:
            for batch in r.split(128):
                loss,n = model(batch)
                total += loss.item()
                count += n.item()
    stats = dict(dev=total/count, positions=count, seconds=time.monotonic()-start, seed=17)
    print(stats, flush=True)
    save_file(model.head.state_dict(), DIR/"model.safetensors")
    (DIR/"training.json").write_text(json.dumps(stats))


def load_span(*, encoder=None):
    model = SpanModel(encoder=encoder).eval()
    model.head.load_state_dict(load_file(DIR/"model.safetensors"))
    return model


if __name__ == "__main__":
    torch.set_num_threads(1)
    torch.manual_seed(17)
    train(SpanModel())
