"""Local per-key segmentation. Tags 1,2 consume a Han pair, 3 copies one literal."""
import json
from collections import defaultdict
import numpy as np
from general.dataset import ROOT

OUT = ROOT/"private/script-model"
DATA = ROOT/"data/corpus/script-labels.jsonl"
ALPHABET = " abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_+"


def typed(row):
    return "".join(c if c.isascii() else k for c,k in row["alignment"])


def encode(raw):
    return [ALPHABET.index(c) for c in raw]


def technical(rows):
    """Synthetic version and unit spans, optionally surrounded by real Han keys."""
    import random
    import re
    from general.mixed_benchmark import reserved
    rng = random.Random(23)
    words = sorted({w.lower() for s,y in rows["train"]
                    for w in re.findall("[A-Za-z]{3,12}", "".join(c if t==3 else " " for c,t in zip(s,y)))})
    chinese = [s for s,y in rows["train"] if 3 not in y and len(s)<=24]
    held = reserved() | {s.lower() for s,_ in rows["dev"]}
    def span():
        s = rng.choice(chinese)
        return s[:rng.randrange(1,len(s)//2+1)*2]
    for _ in range(32000):
        left,right = span() if rng.random()<.8 else "",span() if rng.random()<.3 else ""
        name = rng.choice(words) if rng.random()<.6 else ""
        v = str(rng.randrange(1,500))
        if rng.random()<.5:
            v += "."+str(rng.randrange(10))
        if rng.random()<.45:
            v += "-"+str(rng.randrange(1,100))
        unit = rng.choice("b kb mb gb tb ms ns hz khz mhz ghz px mm cm kg km fps k w h x g m s v t p".split())
        token = name+v+unit
        s = left+token+right
        if len(s)<=64 and s not in held and (not right or s[:-1] not in held):
            yield s, [1,2]*(len(left)//2)+[3]*len(token)+[1,2]*(len(right)//2)


def train(architecture):
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten
    from general.train import Encoder, DILATIONS
    mx.random.seed(17)
    rng = np.random.default_rng(17)
    out = OUT if architecture=="conv" else OUT.with_name("script-"+architecture)
    out.mkdir(exist_ok=True)
    rows = defaultdict(list)
    with DATA.open() as f:
        for line in f:
            row = json.loads(line)

            s = typed(row)
            assert s.lower() == row["keys"]
            y = [t for c,_ in row["alignment"] for t in ([3]*len(c) if c.isascii() else [1,2])]
            assert len(y) == len(s)
            rows[row["split"]].append((s,y))
    if architecture=="technical":
        rows["train"].extend(list(technical(rows)))
    def pack(items):
        a = np.zeros((len(items),2,64),np.int32)
        for i,(s,y) in enumerate(items):
            a[i,:,:len(y)] = [encode(s),y]
        return a
    tr = pack(rows["train"])
    dev = pack(rows["dev"])
    def shorten(batch):
        ends = (batch[:,0]!=0).sum(1)-1
        idx = np.flatnonzero(batch[np.arange(len(batch)),1,ends]==2)
        batch[idx,:,ends[idx]] = 0
    partial = dev.copy()
    shorten(partial)
    dev = np.concatenate([dev,partial])
    del rows
    class GlobalEncoder(Encoder):
        def __init__(self):
            super().__init__(len(ALPHABET),4)
            width = self.embed.weight.shape[1]
            self.qkv = nn.Linear(width,3*width)
            self.project = nn.Linear(width,width)
            self.final_norm = nn.LayerNorm(width)

        def __call__(self,x,drop=0.0):
            h = self.encode(x,drop)
            b,n,d = h.shape
            q,k,v = mx.split(self.qkv(h).reshape(b,n,3,4,d//4).transpose(2,0,3,1,4),3,axis=0)
            scores = (q[0] @ k[0].swapaxes(-1,-2)) * ((d//4)**-.5)
            weights = mx.softmax(mx.where(x[:,None,None,:]!=0,scores,-1e9),axis=-1)
            context = (weights @ v[0]).transpose(0,2,1,3).reshape(b,n,d)
            return self.head(self.final_norm(h+self.project(context)))

    class Transformer(nn.Module):
        def __init__(self,cfg):
            super().__init__()
            d=cfg["width"]
            self.embed=nn.Embedding(len(ALPHABET),d)
            self.position=nn.Embedding(64,d)
            self.blocks=nn.TransformerEncoder(cfg["layers"],d,cfg["heads"],cfg["ffn"])
            self.head=nn.Linear(d,4)

        def __call__(self,x,drop=0.0):
            h = self.embed(x) + self.position(mx.arange(x.shape[1]))
            if drop:
                h = mx.where(mx.random.uniform(shape=h.shape)<drop,0,h/(1-drop))
            mask=mx.where(x[:,None,None,:]!=0,0.,-1e9)
            return self.head(self.blocks(h,mask))

    cfg = dict(architecture=architecture,alphabet=ALPHABET)
    if architecture=="transformer":
        cfg.update(width=96,heads=4,layers=3,ffn=192)
        model=Transformer(cfg)
    else:
        model = GlobalEncoder() if architecture in ("attention","technical") else Encoder(len(ALPHABET),4)
        cfg.update(heads=4 if architecture in ("attention","technical") else 0,width=model.embed.weight.shape[1],dilation=list(DILATIONS))
    if architecture=="technical":
        model.load_weights(str(OUT.with_name("script-attention")/"encoder.safetensors"))
    params = model.parameters()
    print(len(tr),len(dev),sum(p.size for _,p in tree_flatten(params)),flush=True)
    opt = optim.AdamW(learning_rate=.001)
    opt.init(params)
    def loss(params,x,y):
        model.update(params)
        l = nn.losses.cross_entropy(model(x,.1),y)
        return (l*(y!=0)).sum()/(y!=0).sum()
    grad = mx.value_and_grad(loss)
    def step(p,state,x,y):
        opt.state = state
        v,g = grad(p,x,y)
        return opt.apply_gradients(g,p),opt.state,v
    step = mx.compile(step,inputs=mx.random.state,outputs=mx.random.state)
    def batches(data):
        lengths = (data[:,0]!=0).sum(1)
        for lo,hi in [(0,12),(12,24),(24,40),(40,64)]:
            bucket = data[(lengths>lo)&(lengths<=hi)]
            for i in range(0,len(bucket),256):
                yield bucket[i:i+256,:,:hi]
    best = -1
    rates = [.0002,.0001] if architecture=="technical" else [.001,.001,.0006,.0003,.00015]
    for epoch,rate in enumerate(rates):
        rng.shuffle(tr)
        chunks = list(batches(tr))
        rng.shuffle(chunks)
        opt.learning_rate = rate
        for b in chunks:
            if rng.random()<.4:
                b = b.copy()
                shorten(b)
            x = b[:,0].copy()
            if rng.random()<.35:
                upper = (x>=27)&(x<=52)
                x[upper]-=26
            params,state,v=step(params,opt.state,mx.array(x),mx.array(b[:,1]))
            opt.state=state
            mx.eval(params,state,v)
        model.update(params)
        counts = np.zeros((2,2),int)
        for b in batches(dev):
            pred=np.array(model(mx.array(b[:,0])).argmax(-1))
            y=b[:,1]
            hit=((pred==y)|(y==0)).all(1)
            mix=(y==3).any(1)
            for i,mask in enumerate([~mix,mix]):
                counts[i]+=[hit[mask].sum(),mask.sum()]
        score = np.mean(counts[:,0]/counts[:,1])
        print(epoch+1,counts.tolist(),score,flush=True)
        if score>best:
            best=score
            mx.save_safetensors(str(out/"encoder.safetensors"),dict(tree_flatten(params)))
            (out/"config.json").write_text(json.dumps(dict(cfg,epoch=epoch+1)))


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--architecture",choices=["conv","attention","transformer","technical"],default="conv")
    train(parser.parse_args().architecture)
