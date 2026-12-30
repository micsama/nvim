"""Fine-tune the whole parallel encoder for direct conversion, without lexical features."""
import argparse
import json
import math
import time

import numpy as np
import torch
from torch.nn import functional as F
from safetensors.torch import save_file

from general.check_denoise import load_model
from general.key_actions import OUT
from general.key_model import data
from general.key_switch import expand, load_encoder


def objective(model, batch):
    ids, active, code, truth = model.targets(batch)
    # Match actual inference: no answers visible. Focus supervision on output
    # choices; keep some loss on the predictable second slot of each Han.
    scores = model.predict(ids, code, torch.zeros_like(ids), ids.new_ones((len(ids),1)).float())
    loss = F.cross_entropy(scores.transpose(1,2),truth,reduction="none")
    w = torch.where(truth == 1,.25,1.)*active
    return (loss*w).sum(), w.sum()


def train(mode):
    torch.manual_seed(91)
    torch.set_num_threads(1)
    rng = np.random.default_rng(91)
    model = load_model("large")
    dest = OUT / (mode + "-large")
    dest.mkdir(exist_ok=True)
    if mode != "direct":
        load_encoder(model, "direct")
        if mode == "deep":
            expand(model)
    model.cuda().train()
    corpus = "direct-data" if mode == "direct" else "switch-data"
    with np.load(OUT / corpus / "rows.npz") as archive:
        rows = [torch.from_numpy(archive[k]).cuda() for k in archive.files]
    # Rehearse mixed and existing short windows to limit forgetting.
    factors = (.30, .08) if mode == "direct" else (.14, .05)
    for key, ratio in zip(("train", "extra"), factors, strict=True):
        for part in data(key,False):
            rows.append(part[torch.randperm(len(part), device="cuda")[:round(ratio*len(part))]])
    batches = []
    for r in rows:
        order = torch.randperm(len(r),device="cuda")
        batches.extend((r,b) for b in order.split(min(1024,16384//r.size(-1))))
    rng.shuffle(batches)
    lr = .00012 if mode == "direct" else .00007
    opt = torch.optim.AdamW(model.parameters(), lr=lr, fused=True)
    params = sum(p.numel() for p in model.parameters())
    print(mode, "parameters", params, flush=True)
    print("windows",sum(map(len,rows)),"steps",len(batches),flush=True)
    start = time.monotonic()
    for i,(r,b) in enumerate(batches,1):
        opt.param_groups[0]["lr"] = lr*min(i/60,1.)*(.55+.45*math.cos(math.pi*i/len(batches)))
        opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda",dtype=torch.bfloat16):
            s,n = objective(model,r[b])
            loss = s/n
        loss.backward()
        norm = torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
        opt.step()
        if i==1 or i%100==0:
            print(i,loss.item(),norm.item(),round(time.monotonic()-start,1),flush=True)
            if not math.isfinite(norm.item()):
                raise ValueError("non-finite gradient")
    meta = dict(mode=mode,parameters=params,seed=91,steps=len(batches),windows=sum(map(len,rows)),seconds=time.monotonic()-start)
    save_file(model.state_dict(),dest/"model.safetensors")
    (dest/"training.json").write_text(json.dumps(meta))
    print(meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["direct", "switch", "deep"], nargs="?", default="direct")
    train(parser.parse_args().mode)
