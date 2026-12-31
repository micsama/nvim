"""Fit the packed W4 transducer to its float teacher on existing train windows."""
import copy
import json
import math
import time

import numpy as np
import torch
from torch.nn import functional as F
from safetensors.torch import load_file, save_file

from training.model.transduce import Transducer, CACHE, LEX, OUT, english_batches
from training.model.joint_quant import restored

SOURCE = OUT / "transduce-phrases-lccc"
DEST = OUT / "transduce-phrases-lccc-qat"


def train():
    torch.manual_seed(206)
    torch.set_num_threads(1)
    DEST.mkdir(exist_ok=True)
    teacher = Transducer(english=True, phrases=True)
    teacher.entries = torch.from_numpy(np.load(CACHE / "entries.npy"))
    teacher.phrases.entries = torch.from_numpy(np.load(LEX / "entries.npy"))
    teacher.load_state_dict(load_file(SOURCE / "model.safetensors"))
    # Keep dropout off in both networks. Only the student receives gradients.
    teacher.eval().cuda()
    student = copy.deepcopy(teacher)
    teacher.requires_grad_(False)
    large = [(p, torch.empty_like(p)) for p in student.parameters()
             if p.ndim == 2 and p.numel() >= 65536 and p.shape[1]%64 == 0]
    groups = english_batches(True)
    opt = torch.optim.AdamW(student.parameters(), fused=True, weight_decay=0.)
    start = time.monotonic()
    for step,batch in enumerate(groups,1):
        opt.zero_grad(set_to_none=True)
        opt.param_groups[0]["lr"] = 1.5e-5*min(step/40,1)*(.55+.45*math.cos(math.pi*step/len(groups)))
        # Straight-through gradients: keep FP32 masters and use exactly the
        # deployment rounding in each forward and backward pass.
        with torch.no_grad():
            for p, master in large:
                master.copy_(p)
                block = p.view(-1,64)
                scale = (block.abs().amax(1,keepdim=True)/7).half().float()
                scale.masked_fill_(scale == 0, 1.)
                block.div_(scale).round_().clamp_(-7,7).mul_(scale)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            with torch.no_grad():
                soft = teacher(batch, logits=True)
            pred = student(batch, logits=True)
        labels = batch[:,4].long()
        ce = F.cross_entropy(pred.flatten(0,1), labels.flatten(), ignore_index=-100)
        logp = (pred/1.5).log_softmax(-1).clamp_min(-100)
        distill = -((soft/1.5).softmax(-1)*logp).sum(-1)
        loss = .2*ce + .8*1.5**2*(distill*(labels>=0)).sum()/(labels>=0).sum()
        loss.backward()
        with torch.no_grad():
            for p,master in large:
                p.copy_(master)
        norm = torch.nn.utils.clip_grad_norm_(student.parameters(),1.,error_if_nonfinite=True)
        opt.step()
        if step==1 or step%100==0:
            print(step,len(groups),ce.item(),norm.item(),round(time.monotonic()-start,1),flush=True)
    meta = dict(seed=206, teacher=SOURCE.name, windows=sum(map(len,groups)),
                steps=len(groups), seconds=time.monotonic()-start, bits=4)
    save_file(student.state_dict(),DEST/"model.safetensors")
    (DEST/"training.json").write_text(json.dumps(meta))
    print(meta,flush=True)


def evaluate():
    from training.eval.check_transduce import load, samples, search
    from collections import Counter, defaultdict
    net = load("transduce-phrases", lccc=True)
    net.load_state_dict({k:torch.from_numpy(restored(v.numpy(),4))
                         for k,v in load_file(DEST/"model.safetensors").items()})
    net.cuda()
    for split in ("dev","joint-dev"):
        rows = sorted(samples(net,split),key=lambda r:len(r[2]))
        stats = defaultdict(Counter)
        for i in range(0,len(rows),192):
            if i%9600==0:
                print(split,i,len(rows),flush=True)
            batch = rows[i:i+192]
            results = search(net,[(l,r) for _,l,r,_ in batch],4)
            for (group,_,_,gold), out in zip(batch,results,strict=True):
                tag = "all" if split=="joint-dev" else ("mixed" if group.startswith("mixed-dev") else "dialogue")
                for k in (group,tag):
                    stats[k].update(n=1, first=int(out[0] in gold),three=int(not gold.isdisjoint(out[:3])))
        for k,v in sorted(stats.items()):
            print(k,json.dumps(v),flush=True)


if __name__ == "__main__":
    train()
    evaluate()
