"""End-to-end conditional likelihood over all legal complete key conversions."""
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
from general.key_denoise import Alphabet, CONT, Denoiser, OUT
from general.key_refine import Correction

MODES = ("plain", "feedback")


def partition(scores, active):
    """Sum paths in log space. A Han consumes two keys except at the final key."""
    # The all-masked case (e.g. digits) must have a finite backward pass.
    han = torch.logsumexp(scores[..., 2:].clamp_min(-1e9), -1)
    more = F.pad(active[:, 1:], (0, 1))
    one = torch.where(more, scores[..., 0], torch.logaddexp(scores[..., 0], han))
    one = one.masked_fill(~active, 0.)
    two = han + F.pad(scores[:, 1:, CONT], (0, 1))
    two = two.masked_fill(~(active & more), -1e9)
    nxt = later = scores.new_zeros(len(scores))
    for a, b in zip(reversed(one.unbind(1)), reversed(two.unbind(1))):
        nxt, later = torch.logaddexp(a + nxt, b + later), nxt
    return nxt


class Conversion(nn.Module):
    def __init__(self, mode):
        super().__init__()
        self.abc = Alphabet(json.loads((OUT / "table.json").read_text()))
        self.base = Denoiser(self.abc, "large")
        self.feedback = Correction(self.base, lexicon=False) if mode == "feedback" else None

    def initialize(self):
        self.base.load_state_dict(load_file(OUT / "switch-large/model.safetensors"))
        if self.feedback is not None:
            state = load_file(OUT / "refine-large/model.safetensors")
            self.feedback.load_state_dict({k:v for k,v in state.items() if not k.startswith("words.")})

    def scores(self, ids, active, code):
        if self.feedback is not None:
            return self.feedback(self.base, ids, active, code, None, words=False)
        return self.base.predict(ids, code, torch.zeros_like(ids), ids.new_ones((len(ids), 1)).float())

    def forward(self, batch):
        ids, active, code, truth = self.base.targets(batch)
        scores = self.scores(ids, active, code)
        gold = scores.gather(-1, truth.unsqueeze(-1)).squeeze(-1).masked_fill(~active, 0.).sum(1)
        return (partition(scores, active) - gold).sum() / active.sum()

    @torch.no_grad()
    def search(self, queries):
        ids = pad_sequence([torch.tensor(self.abc.input(left, raw)) for left, raw in queries],
                           batch_first=True)
        active, code = self.base.layout(ids)
        scores = self.scores(ids, active, code)
        return [paths(self.abc, raw, scores[i, active[i]]) for i, (_, raw) in enumerate(queries)]


def load(mode):
    model = Conversion(mode)
    model.load_state_dict(load_file(OUT / ("e2e-" + mode) / "model.safetensors"))
    return model.eval()


def batches():
    # Same examples and order for both models, independent of model initialization.
    rng = np.random.default_rng(141)
    groups = []
    for corpus in ("direct-data", "switch-data"):
        with np.load(OUT / corpus / "rows.npz") as archive:
            for k in sorted(archive.files):
                rows = archive[k]
                order = rng.permutation(len(rows))[:len(rows)//2]
                part = torch.from_numpy(rows[order]).cuda()
                groups.extend(part.split(min(1024, 14200//part.size(-1))))
    rng.shuffle(groups)
    return groups


def train(mode):
    torch.manual_seed(141)
    torch.set_num_threads(1)
    model = Conversion(mode)
    model.initialize()
    model.cuda().train()
    groups = batches()
    dest = OUT / ("e2e-" + mode)
    dest.mkdir(exist_ok=True)
    meta = dict(mode=mode, params=sum(p.numel() for p in model.parameters()),
                steps=len(groups), windows=sum(map(len, groups)), seed=141)
    print(meta, flush=True)
    opt = torch.optim.AdamW(model.parameters(), fused=True)
    start = time.monotonic()
    for i, batch in enumerate(groups, 1):
        opt.param_groups[0]["lr"] = .000065 * min(i/45, 1.) * (.55+.45*math.cos(math.pi*i/len(groups)))
        opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            loss = model(batch)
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
    parser.add_argument("mode", choices=MODES)
    train(parser.parse_args().mode)
