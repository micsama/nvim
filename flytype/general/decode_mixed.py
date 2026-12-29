"""Offline mixed-script candidate generator. Never use target spans to decode."""
import argparse
import json
import re
import time
from collections import Counter
import numpy as np
from safetensors.numpy import load_file
from general.eval import Predictor, direct, hidden, transformer, ROOT
from general.script_model import OUT, DATA, typed


class Mixed:
    def __init__(self, checkpoint, folder=OUT):
        self.han = Predictor(checkpoint)
        self.cfg = json.loads((folder/"config.json").read_text())
        self.w = load_file(folder/"encoder.safetensors")
        self.ids = {c:i for i,c in enumerate(self.cfg["alphabet"])}

    def features(self, ids):
        w = self.w
        heads = self.cfg["heads"]
        n,d = len(ids),self.cfg["width"]
        def norm(x,key):
            z = x-x.mean(-1,keepdims=True)
            return z/np.sqrt((z*z).mean(-1,keepdims=True)+1e-5)*w[key+".weight"]+w[key+".bias"]
        def attend(q,k,v):
            scores = q @ k.swapaxes(-1,-2) / np.sqrt(np.float32(d//heads))
            weights = np.exp(scores-scores.max(-1,keepdims=True))
            return ((weights/weights.sum(-1,keepdims=True)) @ v).transpose(1,0,2).reshape(n,d)
        if self.cfg.get("architecture")=="transformer":
            h = w["embed.weight"][ids] + w["position.weight"][:n]
            return transformer(w,h,self.cfg)
        h = hidden(w,self.cfg["dilation"],ids)
        if heads:
            qkv = h @ w["qkv.weight"].T + w["qkv.bias"]
            context = attend(*qkv.reshape(n,3,heads,d//heads).transpose(1,2,0,3))
            h = norm(h + context @ w["project.weight"].T + w["project.bias"],"final_norm")
        return h

    def mask(self, raw):
        ids = [self.ids[c] for c in raw]
        h = self.features(ids)
        logits = h @ self.w["head.weight"].T + self.w["head.bias"]
        # Choose the highest-scoring path of legal pairs and literal bytes.
        cost = [0.]
        sizes = [0]
        for i,c in enumerate(raw,1):
            best = cost[-1]+float(logits[i-1,3])
            size = 1
            if i==len(raw) and c in self.han.code:
                partial = cost[-1]+float(logits[i-1,1])
                if partial>best:
                    best,size=partial,-1
            if i>=2 and raw[i-2:i] in self.han.code:
                pair = cost[-2]+float(logits[i-2,1]+logits[i-1,2])
                if pair>best:
                    best,size = pair,2
            cost.append(best)
            sizes.append(size)
        i=len(raw)
        result=[]
        while i:
            result.append({2:"ZZ",1:"E",-1:"Z"}[sizes[i]])
            i-=abs(sizes[i])
        return "".join(reversed(result))

    def render(self,raw,mask,left=""):
        out=""
        for run in re.finditer("Z+|E+",mask):
            part=raw[run.start():run.end()]
            if run[0][0]=="Z":
                part=direct(self.han.scores(part,left+out),1)[0]
            out+=part
        return out


def evaluate(decoder,split):
    counts=Counter()
    elapsed=[]
    with DATA.open() as f:
        for line in f:
            row=json.loads(line)
            if row["split"]!=split:
                continue
            raw=typed(row)
            start=time.perf_counter_ns()
            mask=decoder.mask(raw)
            elapsed.append((time.perf_counter_ns()-start)/1e6)
            if "E" not in row["mask"]:
                counts["pure"]+=1
                counts["false_mixed"]+=int("E" in mask)
                counts["false_partial"]+=int("E" in decoder.mask(raw[:-1]))
                continue
            kind="latin" if re.search("[a-zA-Z]",row["target"]) else "digit"
            counts[kind]+=1
            counts[kind+"_mask"]+=int(mask==row["mask"])
            counts[kind+"_text"]+=int(decoder.render(raw,mask)==row["target"])
            if kind=="latin":
                counts["lower_mask"]+=int(decoder.mask(raw.lower())==row["mask"])
    print(split,dict(counts))
    print("boundary ms p50/p95",np.percentile(elapsed,[50,95]))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--architecture",choices=["conv","attention","transformer","technical"],default="conv")
    parser.add_argument("--split",choices=["dev","test"])
    parser.add_argument("inputs",nargs="*")
    args=parser.parse_args()
    decoder=Mixed(ROOT/"private/cursor-expanded",OUT if args.architecture=="conv" else OUT.with_name("script-"+args.architecture))
    if args.split:
        evaluate(decoder,args.split)
    for raw in args.inputs:
        mask=decoder.mask(raw)
        print(raw,mask,decoder.render(raw,mask))
