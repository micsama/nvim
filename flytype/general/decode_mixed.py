"""Offline mixed-script candidate generator. Never use target spans to decode."""
import argparse
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
from safetensors.numpy import load_file
from general.eval import Predictor, direct, hidden, transformer, ROOT
from general.script_model import OUT
from general.mixed_benchmark import records
from general.scale_eval import decode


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


def evaluate(decoder, split, resources=None):
    # The model sees keys alone. Replay lowercase even for originally capitalized names.
    rows = list(records(split))
    masks = {}
    elapsed = []
    for row in rows:
        for raw in (row["raw"], row["raw"].lower()):
            if raw not in masks:
                start = time.perf_counter_ns()
                masks[raw] = decoder.mask(raw)
                elapsed.append((time.perf_counter_ns()-start)/1e6)

    if resources:
        # Decode only *predicted* Han runs. An intervening literal ends the Han context.
        spans = sorted({raw[m.start():m.end()] for raw, mask in masks.items()
                        for m in re.finditer("Z+", mask)})
        choices = decode(resources, (("", s) for s in spans))
        first = {s: cs[0] if cs else "" for s, cs in zip(spans, choices, strict=True)}

    counts = defaultdict(Counter)
    for row in rows:
        group, gold = row["group"], row["mask"]
        mode = "half" if gold.count("Z") % 2 else "full"
        for case in (("typed",) if group == "han" else ("typed", "lower")):
            raw = row["raw"] if case == "typed" else row["raw"].lower()
            pred = masks[raw]
            stat = counts[f"{group}/{mode}/{case}"]
            stat["n"] += 1
            stat["mask"] += pred == gold
            if group == "han":
                stat["false_english"] += "E" in pred
                if len(raw) in (3, 4):
                    stat["two_han"] += 1
                    stat["two_han_false"] += "E" in pred
            if resources:
                out = []
                for run in re.finditer("Z+|E+", pred):
                    part = raw[run.start():run.end()]
                    out.append(first[part] if run[0][0] == "Z" else part)
                text = "".join(out)
                stat["exact"] += text in row["targets"]
                stat["ignore_case"] += any(text.lower() == t.lower() for t in row["targets"])
    print(json.dumps(dict(split=split, counts=counts,
                          python_mask_ms_p95=np.percentile(elapsed, 95)), indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--architecture",choices=["conv","attention","transformer","technical"],default="conv")
    parser.add_argument("--split",choices=["dev","test"])
    parser.add_argument("--resources", type=Path, help="Use the native Han decoder for full text metrics")
    parser.add_argument("inputs",nargs="*")
    args=parser.parse_args()
    decoder=Mixed(ROOT/"private/cursor-modern",OUT if args.architecture=="conv" else OUT.with_name("script-"+args.architecture))
    if args.split:
        evaluate(decoder, args.split, args.resources)
    for raw in args.inputs:
        mask=decoder.mask(raw)
        print(raw,mask,decoder.render(raw,mask))
