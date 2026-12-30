"""Train the two modern encoders with PyTorch, preserving the native exporter layout."""
import json
import math
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import load_file, save_file

from general.dataset import ROOT
from general.train_data import encode_rows, length_batches, modern_chunks
from general.windows import Windows

BASELINE = ROOT / "private/cursor-balanced"


class Attention(nn.Module):
    def __init__(self, width, heads):
        super().__init__()
        self.heads = heads
        for name in ("query_proj", "key_proj", "value_proj", "out_proj"):
            setattr(self, name, nn.Linear(width, width, bias=False))

    def forward(self, x, mask):
        def project(layer):
            return layer(x).unflatten(-1, (self.heads, -1)).transpose(1, 2)
        y = F.scaled_dot_product_attention(project(self.query_proj), project(self.key_proj),
                                           project(self.value_proj), attn_mask=mask)
        return self.out_proj(y.transpose(1, 2).flatten(2))


class Block(nn.Module):
    def __init__(self, width, heads, ffn):
        super().__init__()
        self.attention = Attention(width, heads)
        self.ln1 = nn.LayerNorm(width)
        self.ln2 = nn.LayerNorm(width)
        self.linear1 = nn.Linear(width, ffn)
        self.linear2 = nn.Linear(ffn, width)

    def forward(self, x, mask):
        x = x + self.attention(self.ln1(x), mask)
        return x + self.linear2(F.relu(self.linear1(self.ln2(x))))


class Encoder(nn.Module):
    def __init__(self, cfg):
        super().__init__()
        d = cfg["width"]
        self.dilation = cfg["dilation"]
        n = len(cfg["table"]) + len(cfg["initials"]) + len(cfg["context_chars"])
        self.embed = nn.Embedding(n, d)
        self.mix = nn.ModuleList(nn.Linear(3*d, d) for _ in self.dilation)
        self.norm = nn.ModuleList(nn.LayerNorm(d) for _ in self.dilation)
        tc = cfg["transformer"]
        w = tc["width"]
        self.up = nn.Linear(d, w)
        self.blocks = nn.ModuleDict({
            "layers": nn.ModuleList(Block(w, tc["heads"], tc["ffn"]) for _ in range(tc["layers"])),
            "ln": nn.LayerNorm(w),
        })
        self.down = nn.Linear(w, d)
        self.head = nn.Linear(d, cfg["nclasses"])

    def forward(self, ids):
        live = ids.ne(0)
        h = self.embed(ids) * 8 * live.unsqueeze(-1)
        for delta, layer, norm in zip(self.dilation, self.mix, self.norm):
            ctx = F.pad(h, (0, 0, delta, delta))
            y = layer(torch.cat((ctx[:, :-2*delta], h, ctx[:, 2*delta:]), dim=-1))
            h = norm(h + F.dropout(F.relu(y), 0.15, self.training)) * live.unsqueeze(-1)
        y = self.up(h)
        for block in self.blocks.layers:
            y = block(y, live[:, None, None, :])
        return self.head(h + self.down(self.blocks.ln(y)))


def objective(logits, batch, allowed, masks):
    ids, target = batch.unbind(1)
    n = len(allowed)
    valid = (ids < n) & (target >= 0)
    indices = allowed[torch.where(valid, ids, 0)]
    sub = logits.gather(2, indices.clamp_min(0)).masked_fill(indices < 0, -1e4)
    full = F.cross_entropy(sub.flatten(0, 1).float(), target.masked_fill(~valid, -100).flatten(),
                           reduction="sum")
    # Only the last active key can be a half code. Its target is a global character ID.
    tail = torch.arange(len(ids), device=ids.device), ids.ne(0).sum(1) - 1
    last = ids[tail]
    partial = last >= n
    final = logits[tail].masked_fill(~masks[(last - n).clamp_min(0)], -1e4)
    half = F.cross_entropy(final.float(), target[tail].masked_fill(~partial, -100), reduction="sum")
    return (full + half) / (valid.sum() + partial.sum())


def train(variant, rows, dev, windows, cfg):
    model = Encoder(cfg)
    model.load_state_dict(load_file(BASELINE / "encoder.safetensors"))
    model.cuda()
    opt = torch.optim.AdamW(model.parameters(), lr=4e-5, weight_decay=.01, fused=True)
    allowed = torch.as_tensor(windows.allowed, device="cuda", dtype=torch.long)
    masks = torch.as_tensor(windows.mask, device="cuda")
    rng = np.random.default_rng(17)
    torch.manual_seed(17)
    start = time.monotonic()
    losses = []
    count = 0

    def loss(b):
        batch = torch.as_tensor(b, device="cuda", dtype=torch.long)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            logits = model(batch[:, 0])
        return objective(logits, batch, allowed, masks)

    for chunk in modern_chunks(rows, windows, rng, sum(cfg["dilation"]), variant):
        group = list(length_batches(chunk, variant))
        rng.shuffle(group)
        for b in group:
            opt.zero_grad(set_to_none=True)
            value = loss(b)
            value.backward()
            opt.step()
            losses.append(value.detach())
            count += len(b)
            if len(losses) == 1 or len(losses) % 500 == 0:
                mean = torch.stack(losses[-500:]).mean().item()
                if not math.isfinite(mean):
                    raise ValueError("non-finite training loss")
                print(variant, "steps", len(losses), "windows", count, "loss", mean,
                      "seconds", round(time.monotonic()-start, 2), flush=True)
    model.eval()
    with torch.no_grad():
        total = 0.
        for i in range(0, len(dev), 128):
            b = dev[i:i+128]
            total += loss(b).item() * (b[:, 1] >= 0).sum()
        val = float(total / (dev[:, 1] >= 0).sum())
    if not math.isfinite(val):
        raise ValueError("non-finite validation loss")
    folder = ROOT / "private" / ("cursor-" + variant)
    folder.mkdir(exist_ok=True)
    weights = {k: p.half().cpu().contiguous() for k, p in model.state_dict().items()}
    save_file(weights, folder / "encoder.safetensors")
    (folder / "config.json").write_bytes((BASELINE / "config.json").read_bytes())
    meta = dict(seed=17, backend=str(torch.__version__), warm_start=BASELINE.name, rows=len(rows),
                dev_rows=len(dev), windows_per_epoch=count, best_epoch=1,
                steps=[dict(epoch=1, learning_rate=4e-5, train=torch.stack(losses).mean().item(),
                            dev=val, windows=count, seconds=time.monotonic()-start)])
    (folder / "training.json").write_text(json.dumps(meta, indent=2))
    print(variant, meta, flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("variants", nargs="+", choices=["modern", "modern-pairs"])
    args = parser.parse_args()
    print(torch.__version__, torch.cuda.get_device_name(), flush=True)
    cfg = json.loads((BASELINE / "config.json").read_text())
    rows, dev, ids, derived = encode_rows(cfg["width"], cfg["dilation"], social=True,
                                          cursor=True, expanded="modern")
    windows = Windows(derived, ids)
    assert all(derived[k] == cfg[k] for k in derived)
    dev = windows.sample(dev, np.random.default_rng(27))
    print("rows", len(rows), "dev", len(dev), flush=True)
    for variant in args.variants:
        train(variant, rows, dev, windows, cfg)
