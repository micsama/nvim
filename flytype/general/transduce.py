"""E2. A causal text history joins the key encoder at the next consumed offset."""
import argparse
import json
import math
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import load_file, save_file

from general.causal import D, DIR as LM, History, alphabet
from general.key_actions import OUT, START
from general.key_denoise import Denoiser
from general.key_e2e import batches
from general.key_matches import CACHE, LIMIT, samples

DIR = OUT / "transduce"


class Words(nn.Module):
    """Dynamic Han word actions. All spellings stay available character by character."""
    def __init__(self, abc, lex):
        super().__init__()
        from general.key_span import vocabulary
        index, entries = vocabulary(abc, lex)
        self.register_buffer("index", index, persistent=False)
        self.register_buffer("entries", entries, persistent=False)
        self.state = nn.Linear(384+D, 64)
        self.a = nn.Linear(D, 64)
        self.b = nn.Linear(D, 64)
        self.score = nn.Sequential(nn.Linear(67, 32), nn.SiLU(), nn.Linear(32, 1))
        nn.init.constant_(self.score[-1].bias, -3.)

    def forward(self, net, x, h, codes, following, scores):
        entries = self.entries[self.index[codes, following]]
        i, j, freq = entries.long().unbind(-1)
        a, b = (i-1).clamp_min(0), (j-1).clamp_min(0)
        ua = net.allowed[codes].gather(-1, a)
        ub = net.allowed[following].gather(-1, b)
        table = net.history.embed.weight
        key = self.a(table)[ua] + self.b(table)[ub]
        query = self.state(torch.cat((x,h),-1)).unsqueeze(-2)
        z = scores.logsumexp(-1, keepdim=True)
        pa = scores.gather(-1, a) - z
        stats = torch.stack((freq/1000., pa.clamp_min(-30)/10.,
                             (freq-freq.amax(-1,keepdim=True))/500.), -1)
        value = self.score(torch.cat((key*query, stats), -1)).squeeze(-1).float()
        keep = freq > 0
        if self.training:
            keep = keep & (torch.rand((len(x),1,1),device=x.device) > .2)
        return (value + z).masked_fill(~keep, -torch.inf), a, b


def segment_loss(scores, words, a, b, labels):
    """Marginalize reference-consistent one- and two-character actions."""
    z = torch.cat((scores,words),-1).logsumexp(-1)
    one = scores.gather(-1, labels.clamp_min(0).unsqueeze(-1)).squeeze(-1) - z
    one = one.masked_fill(labels < 0, 0.)
    match = (labels.unsqueeze(-1) == a) & (F.pad(labels[:,1:], (0,1), value=-100).unsqueeze(-1) == b)
    two = (words-z.unsqueeze(-1)).masked_fill(~match, -1e9).clamp_min(-1e9).logsumexp(-1)
    nxt = later = scores.new_zeros(len(scores))
    for single, pair in zip(reversed(one.unbind(1)), reversed(two.unbind(1))):
        nxt, later = torch.logaddexp(single + nxt, pair + later), nxt
    return -nxt.sum() / (labels >= 0).sum()


def english_batches():
    # The existing match cache is keyed by the seed-147 training sample order.
    groups = []
    for name, rows in samples():
        matches = np.load(CACHE / (name + ".npy"), mmap_mode="r")
        first = matches[:, :, 2*LIMIT].astype(np.int32)
        batch = torch.from_numpy(np.concatenate((rows, first[:, None]), axis=1)).cuda()
        groups.extend(batch.split(min(1024, 9600//batch.size(2))))
    np.random.default_rng(147).shuffle(groups)
    return groups


class Transducer(nn.Module):
    def __init__(self, lex=None, *, limited=False, english=False):
        super().__init__()
        self.limited = limited
        self.abc = alphabet()
        self.keys = Denoiser(self.abc, "large")
        self.history = History(len(self.abc.tokens))
        self.fuse = nn.Sequential(nn.Linear(384+D, 256), nn.SiLU(), nn.Linear(256, 385))
        nn.init.zeros_(self.fuse[-1].weight)
        nn.init.zeros_(self.fuse[-1].bias)
        self.words = Words(self.abc, lex) if lex is not None else None
        self.english = nn.Linear(5, 384, bias=False) if english else None
        if english:
            nn.init.zeros_(self.english.weight)
            self.register_buffer("entries", None, persistent=False)
        self.register_buffer("allowed", torch.from_numpy(self.abc.legal()), persistent=False)

    def encode(self, ids, matches=None):
        visible = torch.zeros_like(ids)
        noise = ids.new_ones((len(ids), 1)).float()
        if not self.limited and matches is None:
            return self.keys.encode(ids, visible, noise)
        # A full syllable and two more syllables occupy six keys including
        # the current one. Distribute the five future keys across all layers.
        net = self.keys
        pos = torch.arange(ids.size(1), device=ids.device)
        x = net.symbols(ids) + net.pos(pos) + net.symbols(visible) + net.noise(noise.unsqueeze(-1))
        if matches is not None:
            # The longest covering spelling supplies boundaries and frequency.
            # No word identity, target alignment or mandatory copy.
            entries = self.entries[matches.long()]
            features = torch.cat((entries[..., :2] / 8, entries[..., 6:9]), -1)
            if self.training:
                features = features * (torch.rand((len(ids), 1, 1), device=ids.device) > .25)
            x = x + self.english(features)
        distance = pos[None, :] - pos[:, None]
        padding = ids.eq(0)
        for i, layer in enumerate(net.layers):
            mask = distance > int(i < 5) if self.limited else None
            x = layer(x, src_mask=mask, src_key_padding_mask=padding)
        return net.norm(x)

    def joint(self, x, h, code, literal, *, same_key=False):
        # Slot 0 copies this literal. A Han action consumes both keys directly.
        delta = self.fuse(torch.cat((x, h), -1))
        actions = self.allowed[code]
        tokens = torch.cat((literal.unsqueeze(-1), actions[...,1:].clamp_min(0)), -1)
        def project(layer, states, ids):
            if not same_key:
                return layer(states).gather(-1, ids.clamp_min(0)).float()
            # Single-query CPU decode. Every beam item at this offset has
            # the same valid output rows. Only read those rows from memory.
            selected = ids[0, actions[0] >= 0]
            result = F.linear(states, layer.weight.index_select(0, selected),
                              layer.bias.index_select(0, selected))
            return F.pad(result.float(), (0, ids.size(-1)-len(selected)))

        text = project(self.history.out, h, tokens)
        keyboard = project(self.keys.out, x + delta[...,:384], actions)
        logits = keyboard + torch.sigmoid(delta[...,384:] - 1.5) * text
        return logits.masked_fill(actions < 0, -torch.inf)

    def align(self, batch):
        ids, pos, _, code, labels = batch.long().unbind(1)
        row = torch.arange(len(ids), device=ids.device)[:,None]
        left = ids.eq(START).long().argmax(1, keepdim=True)
        # History is BOS, committed text, gold outputs. At step i only
        # positions up to left+i are visible, excluding output i.
        offset = torch.arange(ids.size(1), device=ids.device)[None,:]
        hist = F.pad(torch.where(offset < left, ids, 0), (1,0), value=START)
        literal = ids[row,pos]
        symbol = self.allowed[code,labels.clamp_min(0)]
        gold = torch.where(labels == 0, literal, symbol)
        index = (left+offset).masked_fill(labels < 0, 0)
        target = torch.where(labels >= 0, index+1, ids.size(1)+1)
        hist = F.pad(hist, (0,1)).scatter_(1, target, gold)[:,:ids.size(1)]
        return ids, pos, code, labels, hist, index

    def forward(self, batch):
        ids, pos, code, labels, hist, index = self.align(batch[:, :5])
        row = torch.arange(len(ids), device=ids.device)[:,None]
        enc = self.encode(ids, batch[:, 5] if self.english is not None else None)
        state, _ = self.history(hist)
        scores = self.joint(enc[row,pos], state[row,index], code, ids[row,pos])
        if self.words is not None:
            _, all_codes = self.keys.layout(ids)
            following = F.pad(all_codes[:,2:], (0,2))[row,pos]
            pair = self.words(self, enc[row,pos], state[row,index], code, following, scores)
            return segment_loss(scores, *pair, labels)
        return F.cross_entropy(scores.flatten(0,1), labels.flatten(), ignore_index=-100)


def train(words, extend, limited, english, adapt, lccc=False):
    from general.key_lexicon import Hints
    from general.key_model import data
    suffix = next((s for active, s in ((extend, "-more"), (words, "-words"), (adapt, "-adapt"),
                                      (limited, "-limited"), (english, "-english")) if active), "")
    english = english or adapt
    run = "-lccc" if lccc else ""
    dest = OUT / ("transduce" + suffix + run)
    torch.manual_seed(206)
    torch.set_num_threads(1)
    dest.mkdir(exist_ok=True)
    net = Transducer(Hints() if words else None, limited=limited, english=english)
    if english:
        net.entries = torch.from_numpy(np.load(CACHE / "entries.npy"))
    if adapt:
        state = load_file(OUT / ("transduce-more" + run) / "model.safetensors")
        state["english.weight"] = net.english.weight.detach()
        net.load_state_dict(state)
    elif extend:
        net.load_state_dict(load_file(OUT / (DIR.name + run) / "model.safetensors"))
    else:
        net.keys.load_state_dict(load_file(OUT / "switch-large/model.safetensors"))
        net.history.load_state_dict(load_file(OUT / (LM.name + run) / "model.safetensors"))
    net.cuda().train()
    parts = english_batches() if english else batches()
    counts = {"direct_switch": sum(map(len, parts))}
    if extend:
        rng = np.random.default_rng(206)
        for split in ("train", "extra"):
            arrays = data(split, False)
            counts[split] = sum(map(len, arrays))
            assert counts[split] > 0
            for arr in arrays:
                order = torch.randperm(len(arr), device=arr.device)
                parts.extend(arr[order].split(min(1024, 9600//arr.size(2))))
        rng.shuffle(parts)
    groups = [small for b in parts for small in b.split(max(1, 9600//b.size(2)))]
    opt = torch.optim.AdamW([{"params": m.parameters()} for m in (net.keys, net.history, net.fuse)], fused=True)
    if words:
        opt.add_param_group({"params": net.words.parameters()})
    if english:
        opt.add_param_group({"params": net.english.parameters()})
    meta = dict(words=words, limited=limited, english=english, adapt=adapt, history=LM.name + run,
                sources=counts, windows=sum(map(len, groups)),
                steps=len(groups), seed=206,
                parameters=sum(p.numel() for p in net.parameters()))
    print(meta, flush=True)
    start = time.monotonic()
    for i, batch in enumerate(groups, 1):
        factor = min(i/60, 1.) * (.55+.45*math.cos(math.pi*i/len(groups)))
        rates = (.000012, .00002, .0001, .003) if adapt else (.000055, .00012, .001, .002)
        for g, lr in zip(opt.param_groups, rates):
            g["lr"] = lr * factor * (.6 if extend else 1.)
        opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            loss = net(batch)
        loss.backward()
        norm = nn.utils.clip_grad_norm_(net.parameters(), 1., error_if_nonfinite=True)
        opt.step()
        if i == 1 or i % 100 == 0:
            print(i, float(loss.detach()), float(norm), round(time.monotonic()-start,1), flush=True)
    meta["seconds"] = time.monotonic()-start
    save_file(net.state_dict(), dest / "model.safetensors")
    (dest / "training.json").write_text(json.dumps(meta))
    print(meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--words", action="store_true")
    variant.add_argument("--extend", action="store_true")
    variant.add_argument("--limited", action="store_true")
    variant.add_argument("--english", action="store_true")
    variant.add_argument("--adapt", action="store_true")
    parser.add_argument("--lccc", action="store_true")
    train(**vars(parser.parse_args()))
