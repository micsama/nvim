"""End-to-end conversion with aligned lexical features or sparse word attention."""
import argparse
import json
import math
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torch.nn.utils.rnn import pad_sequence
from safetensors.torch import load_file, save_file

from general.check_denoise import paths
from general.key_e2e import Conversion, OUT, partition
from general.key_matches import CACHE, LIMIT, Matches, samples
from general.key_lexicon import Hints


class LexicalOutput(nn.Module):
    """Read overlapping spans at each key. A null entry can absorb all attention."""
    def __init__(self, mode, width=384, d=32):
        super().__init__()
        self.mode = mode
        self.query = nn.Linear(width, d)
        self.mark = nn.Linear(7, d)
        if mode == "memory":
            self.source = nn.Linear(width, d, bias=False)
            self.first = nn.Linear(width, d, bias=False)
            self.last = nn.Linear(width, d, bias=False)
        self.value = nn.Sequential(nn.SiLU(), nn.Linear(d, 1))
        nn.init.zeros_(self.value[-1].weight)
        nn.init.zeros_(self.value[-1].bias)

    def forward(self, base, hidden, scores, hits, table):
        present = hits.ne(0)
        if self.training:
            present = present & (torch.rand((len(hits),1,1), device=hits.device) >= .25)
        meta = table[hits]
        offset, size, slot, first, last, en, freq, begin, end, half = meta.unbind(-1)
        marks = torch.stack((en, freq, begin, end, half, size/8, offset/size.clamp_min(1)), -1)
        key = self.mark(marks)
        if self.mode == "memory":
            # Span content comes from the current encoder and shared character
            # embeddings. No trainable parameter indexes the lexicon row.
            start = torch.arange(hits.size(1), device=hits.device)[None,:,None] - offset.long()
            stop = start + size.long()
            batch = torch.arange(len(hits), device=hits.device)[:,None,None]
            prefix = F.pad(self.source(hidden).float().cumsum(1), (0,0,1,0))
            span = (prefix[batch,stop] - prefix[batch,start]) / size.clamp_min(1).unsqueeze(-1)
            chars = F.layer_norm(base.symbols.weight, (hidden.size(-1),))
            key = key + span.to(key.dtype)
            key = key + self.first(chars)[first.long()] + self.last(chars)[last.long()]
        query = self.query(hidden).unsqueeze(-2)
        affinity = (query * key).sum(-1).float() / math.sqrt(key.size(-1))
        affinity = affinity.masked_fill(~present, -torch.inf)
        attention = F.pad(affinity, (0,1)).softmax(-1)[...,:-1]
        values = self.value(key + query).squeeze(-1).float()
        # A word can only send evidence to its own legal action here.
        return scores.scatter_add(-1, slot.long(), attention * 8 * torch.tanh(values))


class LexicalConversion(Conversion):
    def __init__(self, mode):
        super().__init__("plain")
        self.lexical = LexicalOutput(mode)
        self.register_buffer("entries", None, persistent=False)

    def set_lexicon(self, lex):
        self.matches = Matches(self.abc, lex)
        self.entries = torch.from_numpy(self.matches.entries).to(self.base.out.weight.device)

    def predict(self, ids, code, hits):
        h = self.base.encode(ids, torch.zeros_like(ids), ids.new_ones((len(ids), 1)).float())
        scores = self.base.scores(h, code)
        if hits is None:
            return scores
        return self.lexical(self.base, h, scores, hits, self.entries)

    def forward(self, batch, hits):
        ids, active, code, truth = self.base.targets(batch)
        scores = self.predict(ids, code, hits)
        gold = scores.gather(-1, truth.unsqueeze(-1)).squeeze(-1).masked_fill(~active, 0.).sum(1)
        return (partition(scores, active) - gold).sum() / active.sum()

    @torch.no_grad()
    def search(self, queries, *, words=True):
        ids = pad_sequence([torch.tensor(self.abc.input(l, r)) for l,r in queries], batch_first=True)
        active, code = self.base.layout(ids)
        hits = None
        if words:
            hits = torch.zeros((*ids.shape, 3*LIMIT), dtype=torch.int32)
            for i, (left, raw) in enumerate(queries):
                start = min(len(left), 32)+1
                hits[i,start:start+len(raw)] = torch.from_numpy(self.matches.lookup(raw))
        scores = self.predict(ids, code, hits)
        return [paths(self.abc, raw, scores[i, active[i]]) for i, (_, raw) in enumerate(queries)]


def load(mode):
    net = LexicalConversion(mode)
    net.load_state_dict(load_file(OUT / ("lex-"+mode) / "model.safetensors"))
    net.set_lexicon(Hints())
    return net.eval()


def train(mode):
    torch.manual_seed(147)
    torch.set_num_threads(1)
    model = LexicalConversion(mode)
    model.base.load_state_dict(load_file(OUT / "switch-large/model.safetensors"))
    model.entries = torch.from_numpy(np.load(CACHE / "entries.npy"))
    model.cuda().train()
    groups = []
    for name, rows in samples():
        keys = torch.from_numpy(rows).cuda()
        hits = torch.from_numpy(np.load(CACHE / (name+".npy"))).cuda()
        n = min(768, 10240//keys.size(-1))
        groups.extend(zip(keys.split(n), hits.split(n), strict=True))
    np.random.default_rng(147).shuffle(groups)
    dest = OUT / ("lex-"+mode)
    dest.mkdir(exist_ok=True)
    meta = dict(mode=mode, params=sum(p.numel() for p in model.parameters()),
                steps=len(groups), windows=sum(len(x) for x,_ in groups), seed=147)
    print(meta, flush=True)
    opt = torch.optim.AdamW([{"params": model.base.parameters()},
                             {"params": model.lexical.parameters()}], fused=True)
    start = time.monotonic()
    for i, (batch, hits) in enumerate(groups, 1):
        factor = min(i/50, 1.) * (.55+.45*math.cos(math.pi*i/len(groups)))
        for group, lr in zip(opt.param_groups, (.000065, .002), strict=True):
            group["lr"] = lr*factor
        opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            loss = model(batch, hits)
        loss.backward()
        norm = nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
        opt.step()
        if i == 1 or i % 100 == 0:
            print(i, loss.item(), norm.item(), round(time.monotonic()-start, 1), flush=True)
    meta["seconds"] = time.monotonic() - start
    save_file(model.state_dict(), dest / "model.safetensors")
    (dest / "training.json").write_text(json.dumps(meta))
    print(meta, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("channels", "memory"))
    train(parser.parse_args().mode)
