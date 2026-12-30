"""Learn a small residual for adjacent characters, including the committed left edge."""
from collections import Counter
import math
import json

import numpy as np
import torch
from torch.nn import functional as F

from general.key_actions import OUT, ROOT
from general.key_prefix import training_cases
from general.key_refine import load_refiner
from general.check_denoise import paths

DIR = OUT / "context"
COUNTS = DIR / "modern-pairs.tsv"
CONFIG = DIR / "weights.json"
WIDTH = 8


def prepare():
    counts = Counter()
    for line in (ROOT/"data/corpus/modern.tsv").open():
        source, _, text = line.rstrip().split("\t")
        counts.update(text)
        counts.update(text[i:i+2] for i in range(len(text)-1))
    with COUNTS.open("w") as out:
        for s,n in counts.items():
            if n >= 3:
                print(s,n,sep="\t",file=out)
    print("modern.tsv counts", sum(n>=3 for n in counts.values()), flush=True)


class Context:
    def __init__(self):
        self.counts = {}
        for line in COUNTS.open():
            s,n = line.rstrip().split("\t")
            self.counts[s] = math.log1p(int(n))

    def features(self, left, text):
        if not text or any(c.isascii() for c in text):
            return np.zeros(6)
        def pair(a,b):
            log = self.counts.get
            v = log(a+b,0.)
            return v, log(a,0.)+log(b,0.), float(v>0.)
        edge = pair(left[-1],text[0]) if left and not left[-1].isascii() else (0.,0.,0.)
        sums = [sum(xs) for xs in zip(*(pair(a,b) for a,b in zip(text,text[1:])))] if len(text)>1 else [0.]*3
        return np.asarray([*edge,*sums])

    def rank(self, left, scored, weights):
        # Preserve the script decision. Only compare paths with identical non-Han spans.
        if any(c.isascii() for c in scored[0][1]):
            return scored
        ids = [i for i,p in enumerate(scored) if not any(c.isascii() for c in p[1])]
        variants = sorted((scored[i] for i in ids),
                          key=lambda p:p[0] + self.features(left,p[1])@weights, reverse=True)
        result = list(scored)
        for i,p in zip(ids,variants,strict=True):
            result[i] = p
        return result

def fit(model):
    ctx = Context()
    rows = list(training_cases())
    examples = []
    for start in range(0,len(rows),32):
        part = rows[start:start+32]
        for (left,raw,gold), (_,lp) in zip(part,model.search([(l,r) for l,r,t in part],with_scores=True),strict=True):
            pool = [(s,t) for s,t,*_ in paths(model.abc,raw,lp,WIDTH) if not any(c.isascii() for c in t)]
            texts = [t for s,t in pool]
            if gold in texts and len(pool)>1:
                examples.append((pool,left,texts.index(gold)))
    scores = torch.full((len(examples),WIDTH),-1e6)
    labels = torch.zeros(len(examples),dtype=torch.long)
    features = np.zeros((len(examples),WIDTH,6),np.float32)
    for i,(pool,left,label) in enumerate(examples):
        labels[i] = label
        for j,(s,t) in enumerate(pool):
            scores[i,j] = s
            features[i,j] = ctx.features(left,t)
    x = torch.from_numpy(features)
    w = torch.nn.Parameter(torch.zeros(6))
    opt = torch.optim.LBFGS([w],max_iter=60,line_search_fn="strong_wolfe")
    def loss():
        opt.zero_grad()
        value = F.cross_entropy(scores + x@w,labels) + .01*w.square().sum()
        value.backward()
        return value
    opt.step(loss)
    print(len(examples),w.tolist(),loss().item())
    CONFIG.write_text(json.dumps(w.tolist()))


if __name__ == "__main__":
    torch.set_num_threads(1)
    DIR.mkdir(exist_ok=True)
    prepare()
    fit(load_refiner("large"))
