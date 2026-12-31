"""E0. Character LM on public train splits, independent of keyboard layout and keys."""
import argparse
from collections import Counter, defaultdict
import json
import math
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import load_file, save_file

from training.model.key_actions import Alphabet, OUT, ROOT, START, UNKNOWN

DIR = OUT / "causal"
DATA = ROOT / "data/corpus"
D = 256


def alphabet():
    return Alphabet(json.loads((OUT / "table.json").read_text()))


class Block(nn.Module):
    def __init__(self, width=D):
        super().__init__()
        self.norm = nn.LayerNorm(width)
        self.qkv = nn.Linear(width, 3*width)
        self.proj = nn.Linear(width, width)
        self.ff = nn.Sequential(nn.LayerNorm(width), nn.Linear(width, 3*width), nn.GELU(),
                                nn.Linear(3*width, width), nn.Dropout(.1))

    def forward(self, x, past=None):
        n, t, width = x.shape
        q, k, v = self.qkv(self.norm(x)).view(n, t, 3, width//64, 64).permute(2,0,3,1,4).unbind(0)
        if past is not None:
            assert t == 1
            k = torch.cat((past[0], k), 2)
            v = torch.cat((past[1], v), 2)
        y = F.scaled_dot_product_attention(q, k, v, is_causal=past is None)
        x = x + self.proj(y.transpose(1,2).reshape(n, t, width))
        return x + self.ff(x), (k, v)


class History(nn.Module):
    def __init__(self, vocab, width=D, layers=4):
        super().__init__()
        self.embed = nn.Embedding(vocab, width)
        self.position = nn.Embedding(97, width)
        self.blocks = nn.ModuleList(Block(width) for _ in range(layers))
        self.norm = nn.LayerNorm(width)
        self.out = nn.Linear(width, vocab)

    def forward(self, ids, past=None):
        start = 0 if past is None else past[0][0].size(2)
        pos = torch.arange(start, start+ids.size(1), device=ids.device)
        x = self.embed(ids) + self.position(pos)
        cache = []
        for i, block in enumerate(self.blocks):
            x, state = block(x, None if past is None else past[i])
            cache.append(state)
        return self.norm(x), cache


def sources():
    for line in (DATA / "modern.tsv").open():
        ref, _, text = line.rstrip().split("\t")
        yield ref.partition(":")[0], text
    for line in (DATA / "script-labels.jsonl").open():
        row = json.loads(line)
        if row["split"] == "train" and "E" in row["mask"]:
            yield row["source"], row["target"].lower()


def corpus(abc):
    counts = Counter()
    buckets = {n: [] for n in (8,16,24,32,48,64)}
    for source, text in sources():
        if not 2 <= len(text) <= 64:
            continue
        width = next(n for n in buckets if n >= len(text))
        buckets[width].append([START]+[abc.ids.get(c, UNKNOWN) for c in text]+[0]*(width-len(text)))
        counts[source] += 1
    rows = [torch.from_numpy(np.asarray(part, np.int16)).cuda() for part in buckets.values() if part]
    return rows, dict(counts)


def lccc_rows():
    root = OUT / "causal-data"
    rows, sources = [], []
    for i in range(2):
        meta = json.loads((root / f"train-{i}.json").read_text())
        assert meta["shard"] == i and meta["split"] == "train"
        sources.append(meta)
        for name, count in meta["buckets"].items():
            array = np.load(root / name)
            assert array.dtype == np.int16 and len(array) == count
            rows.append(torch.from_numpy(array).cuda())
    return rows, sources


def validation(abc):
    # Full inputs only, since half-input versions repeat the same references.
    groups = defaultdict(list)
    for line in (OUT.parent / "benchmark-v1/joint-dev.jsonl").open():
        row = json.loads(line)
        if len(row["keys"]) % 2:
            continue
        left, text = row["left"], row["targets"][0]
        seq = [abc.ids.get(c, UNKNOWN) for c in left+text]
        groups[row["group"]].append(([START]+seq[:-1], [0]*len(left)+seq[len(left):]))
    for group, rows in groups.items():
        width = max(len(x) for x, _ in rows)
        groups[group] = torch.tensor([[x+[0]*(width-len(x)), y+[0]*(width-len(y))]
                                      for x, y in rows], device="cuda")
    return groups


@torch.no_grad()
def evaluate(net, groups):
    net.eval()
    result = {}
    for name, rows in groups.items():
        loss = 0
        for batch in rows.split(256):
            h, _ = net(batch[:, 0])
            loss = loss + F.cross_entropy(net.out(h).flatten(0, 1), batch[:, 1].flatten(),
                                          ignore_index=0, reduction="sum")
        result[name] = round(float(loss / rows[:, 1].count_nonzero()), 5)
    net.train()
    return result


def train(lccc=False):
    torch.manual_seed(206)
    torch.set_num_threads(1)
    dest = OUT / "causal-lccc" if lccc else DIR
    dest.mkdir(exist_ok=True)
    abc = alphabet()
    net = History(len(abc.tokens)).cuda().train()
    rows, counts = corpus(abc)
    sources = []
    dev = {}
    if lccc:
        net.load_state_dict(load_file(DIR / "model.safetensors"))
        extra, sources = lccc_rows()
        # Rehearse the original mixed and technical sources throughout the run.
        rows = rows * 2 + extra
        dev = validation(abc)
    rng = np.random.default_rng(206)
    opt = torch.optim.AdamW(net.parameters(), fused=True, betas=(.9,.98))
    step = 0
    meta = dict(seed=206, counts=counts, parameters=sum(p.numel() for p in net.parameters()),
                tokens=sum(int(r[:,1:].count_nonzero()) for r in rows))
    if lccc:
        meta.update(lccc=sources, base_passes=2, init="causal", initial_nll=evaluate(net, dev))
    print(meta, flush=True)
    start = time.monotonic()
    epochs = 2 if lccc else 3
    peak = .00055 if lccc else .0012
    for epoch in range(1, epochs+1):
        groups = []
        for part in rows:
            width = part.size(1)-1
            size = min(4096, 24576//width) if lccc else min(1536, 16384//width)
            groups.extend((part, idx) for idx in torch.randperm(len(part), device="cuda").split(size))
        rng.shuffle(groups)
        total = count = 0
        for part, idx in groups:
            step += 1
            opt.param_groups[0]["lr"] = peak*min(1.,step/180)*(.58+.42*math.cos(math.pi*step/(epochs*len(groups))))
            opt.zero_grad(set_to_none=True)
            batch = part[idx].long()
            with torch.autocast("cuda", dtype=torch.bfloat16):
                h, _ = net(batch[:,:-1])
                labels = batch[:,1:].reshape(-1)
                loss = F.cross_entropy(net.out(h).flatten(0,1), labels, ignore_index=0)
            loss.backward()
            norm = nn.utils.clip_grad_norm_(net.parameters(), 1., error_if_nonfinite=True)
            opt.step()
            n = labels.count_nonzero()
            total = total + loss.detach()*n
            count = count + n
            if step == 1 or step % 200 == 0:
                print(step, "/", epochs*len(groups), float(total/count), float(norm),
                      round(time.monotonic()-start, 1), flush=True)
        meta.update(epoch=epoch, steps=step, train_nll=float(total/count), seconds=time.monotonic()-start)
        if lccc:
            meta["dev_nll"] = evaluate(net, dev)
        save_file(net.state_dict(), dest / "model.tmp")
        (dest / "model.tmp").replace(dest / "model.safetensors")
        (dest / "training.json").write_text(json.dumps(meta))
        print(meta, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lccc", action="store_true")
    train(**vars(parser.parse_args()))
