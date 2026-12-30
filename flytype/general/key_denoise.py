"""Masked discrete denoising over raw key slots. No target boundaries at inference."""
import argparse
import json
import math
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import save_file

from general.key_actions import Alphabet, OUT, START
from general.key_model import data

# Width, layers. Six or eight 48-wide heads on larger models.
SIZES = {"small": (192, 4), "medium": (288, 6), "large": (384, 8)}
MASK, CONT = 0, 1


class Denoiser(nn.Module):
    def __init__(self, abc, size):
        super().__init__()
        self.abc = abc
        width, layers = SIZES[size]
        self.symbols = nn.Embedding(len(abc.tokens), width)
        self.pos = nn.Embedding(97, width)
        self.noise = nn.Linear(1, width)
        self.layers = nn.ModuleList(nn.TransformerEncoderLayer(
            width, width//48, 3*width, dropout=.1, batch_first=True, norm_first=True)
            for _ in range(layers))
        self.norm = nn.LayerNorm(width)
        self.out = nn.Linear(width, len(abc.tokens))
        lookup = torch.zeros(128, 128, dtype=torch.long)
        for k, idx in abc.index.items():
            if k:
                lookup[abc.ids[k[0]], abc.ids[k[1]] if len(k) > 1 else 0] = idx
        self.register_buffer("lookup", lookup, persistent=False)
        # Slot 0 copies, 1 continues, slots >=2 emit a legal Han character.
        base = torch.from_numpy(abc.legal())
        self.register_buffer("legal", torch.cat([base[:, :1], torch.ones_like(base[:, :1]),
                                                base[:, 1:]], 1), persistent=False)

    def layout(self, ids):
        active = (ids == START).cumsum(1).bool() & (ids != START) & (ids != 0)
        raw = ids.masked_fill(~active, 0)
        code = self.lookup[raw, F.pad(raw[:, 1:], (0, 1))]
        return active, code

    def encode(self, ids, visible, t):
        x = self.symbols(ids) + self.pos(torch.arange(ids.size(1), device=ids.device))
        x = x + self.symbols(visible) + self.noise(t.float().unsqueeze(-1))
        for layer in self.layers:
            x = layer(x, src_key_padding_mask=ids.eq(0))
        return self.norm(x)

    def scores(self, hidden, code):
        logits = self.out(hidden)
        allowed = self.legal[code]
        return logits.gather(-1, allowed.clamp_min(0)).masked_fill(allowed < 0, -torch.inf).float()

    def predict(self, ids, code, visible, t):
        return self.scores(self.encode(ids, visible, t), code)

    def targets(self, batch):
        ids, pos, _, _, labels = batch.long().unbind(1)
        active, code = self.layout(ids)
        # The unused positions in pos all point to 0, outside the raw suffix.
        slots = torch.where(labels > 0, labels + 1, 0)
        truth = torch.full_like(ids, CONT).scatter_(1, pos, slots).masked_fill(~active, 0)
        return ids, active, code, truth

    def forward(self, batch):
        ids, active, code, truth = self.targets(batch)
        # Sample a masking probability for each example, including fully hidden starts.
        t = torch.rand((len(ids), 1), device=ids.device) if self.training else torch.ones_like(ids[:, :1])
        t = torch.where(t > .75, 1., t)
        masked = active & (torch.rand_like(ids, dtype=torch.float32) < t)
        values = self.legal[code, truth]
        visible = torch.where(active & ~masked, torch.where(truth == 0, ids, values), MASK)
        scores = self.predict(ids, code, visible, t)
        loss = F.cross_entropy(scores.flatten(0, 1), truth.masked_fill(~masked, -100).flatten(),
                               reduction="sum")
        return loss / masked.sum().clamp_min(1)


def train(size, epochs, *, refine=False):
    torch.manual_seed(17)
    torch.set_num_threads(1)
    rng = np.random.default_rng(17)
    folder = OUT / (("refine-" if refine else "denoise-") + size)
    folder.mkdir(exist_ok=True)
    if refine:
        from general.key_refine import Refiner
        model = Refiner(size).cuda()
    else:
        model = Denoiser(Alphabet(json.loads((OUT/"table.json").read_text())), size).cuda()
    trained = model.head if refine else model
    rows = data("train", refine) + data("extra", refine)
    dev = data("dev", refine)
    batches = []
    for j, part in enumerate(rows):
        limit = min(1024, 16384//part.size(-1))
        batches.extend((j, start, limit) for start in range(0, len(part), limit))
    print(size, "parameters", sum(p.numel() for p in model.parameters()),
          "steps/epoch", len(batches), "rows", sum(map(len, rows)), flush=True)
    opt = torch.optim.AdamW(trained.parameters(), lr=.0005, fused=True)
    best, step, start = math.inf, 0, time.monotonic()
    for epoch in range(1, epochs+1):
        model.train()
        order = [torch.randperm(len(part), device="cuda") for part in rows]
        rng.shuffle(batches)
        for j, i, n in batches:
            step += 1
            opt.param_groups[0]["lr"] = .0005 * min(1., step/200) * (
                .6 + .4*math.cos(math.pi*step/(len(batches)*epochs)))
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                loss = model(rows[j][order[j][i:i+n]])
            loss.backward()
            norm = nn.utils.clip_grad_norm_(trained.parameters(), 1.)
            opt.step()
            if step == 1 or step % 250 == 0:
                print(step, loss.item(), norm.item(), round(time.monotonic()-start, 1), flush=True)
                if not math.isfinite(norm.item()):
                    raise ValueError("non-finite gradient")
        model.eval()
        total = count = 0
        with torch.no_grad():
            for part in dev:
                for b in part.split(128):
                    n = model.layout(b[:, 0].long())[0].sum().item()
                    total += model(b).item()*n
                    count += n
        value = total/count
        print("epoch", epoch, "fully masked dev loss", value, flush=True)
        if value < best:
            best = value
            save_file(trained.state_dict(), folder/"model.safetensors")
            (folder/"training.json").write_text(json.dumps(dict(
                size=size, seed=17, step=step, epoch=epoch, dev=value)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("size", choices=SIZES)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--refine", action="store_true")
    args = parser.parse_args()
    train(args.size, args.epochs, refine=args.refine)
