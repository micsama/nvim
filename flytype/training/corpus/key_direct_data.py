"""Public training only: short conversions, half codes and technical Chinese."""
import argparse
from collections import Counter, defaultdict
import json
import random

import numpy as np

from training.model.key_actions import Alphabet, ROOT, OUT, START, add, reserved

DIRECT = OUT / "direct-data"


def held_keys():
    held = set(reserved())
    for part in ("dev","test"):
        for line in (OUT.parent/"benchmark-v1"/(part+".jsonl")).open():
            held.add(json.loads(line)["keys"])
    for line in (OUT.parent/"benchmark-v1/dialogue-dev.jsonl").open():
        held.add(json.loads(line)["keys"])
    for line in (ROOT/"data/corpus/script-labels.jsonl").open():
        r = json.loads(line)
        if r["split"] == "dev":
            held.update((r["keys"].lower(),r["keys"][:-1].lower()))
    return held


def prepare():
    abc = Alphabet(json.loads((OUT/"table.json").read_text()))
    held = held_keys()
    rng = random.Random(91)
    counts = Counter()
    buckets = {}
    DIRECT.mkdir(exist_ok=True)
    with (DIRECT/"sources.jsonl").open("w") as manifest:
        for file in ("extra","more","balanced","lccc/social","modern"):
            for number,line in enumerate((ROOT/"data/corpus"/(file+".tsv")).open(),1):
                ref,keys,text,*_ = line.rstrip().split("\t")
                if file=="lccc/social":
                    if ref!="train":
                        continue
                    source = "lccc"
                else:
                    source = ref.partition(":")[0]
                if source in ("poetry","idiom","rednote") or len(keys)!=2*len(text) or len(text)<2:
                    continue
                style = ("dialogue" if source in ("lccc","dulemon","crosswoz") else
                         "forum" if source in ("v2ex","tieba") else
                         "lexicon" if source=="jieba" or source.startswith("THUOCL") else
                         "reference" if source=="wiki" else "technical")
                rate = .09 if file=="modern" else .30 if style in ("forum","dialogue") else .85
                if rng.random() >= rate:
                    continue
                n = len(text)
                length = min(n,rng.choice([2,2,2,3,4,6,n,n]))
                start = rng.randrange(n-length+1)
                end = start+length
                left = text[max(0,start-8):start] if rng.random()<.58 else ""
                half = rng.random()<.58
                raw = keys[2*start:2*end-int(half)]
                target = text[start:end]
                if raw in held or any(c not in abc.choices.get(raw[2*i:2*i+2],"")
                                      for i,c in enumerate(target)):
                    continue
                add(buckets, "direct", abc, left, raw, target)
                counts[style] += 1
                print(json.dumps([source,style,file,number,start,end,half,len(left)]),file=manifest)
    np.savez_compressed(DIRECT/"rows.npz", **{str(w):np.stack(rows) for (_,w),rows in buckets.items()})
    print(counts, sum(counts.values()), flush=True)


def audit_context():
    """Count actual lowercase copy vs conversion examples in the original training arrays."""
    abc = Alphabet(json.loads((OUT / "table.json").read_text()))
    counts = Counter()
    scripts = defaultdict(set)
    for split in ("train", "extra"):
        for path in sorted(OUT.glob(split + "-*.npy")):
            rows = np.load(path)
            ids, labels = rows[:, 0], rows[:, 4]
            start = (ids == START).argmax(1)
            lengths = (ids != 0).sum(1) - start - 1
            copies = (labels == 0).sum(1)
            counts["windows"] += len(rows)
            for i in np.flatnonzero((start > 0) & ((lengths <= 8) | (copies == lengths))):
                raw = "".join(abc.tokens[j] for j in ids[i, start[i]+1:])
                if not (raw.isalpha() and raw.islower()):
                    continue
                if copies[i] == lengths[i]:
                    counts["lowercase_copy_with_context"] += 1
                if lengths[i] <= 8:
                    scripts[raw].add("copy" if copies[i] == lengths[i] else
                                     "han" if copies[i] == 0 else "mixed")
    counts["distinct_short_keys"] = len(scripts)
    counts["both_copy_and_han"] = sum({"copy", "han"} <= modes for modes in scripts.values())
    print(json.dumps(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", action="store_true")
    if parser.parse_args().audit:
        audit_context()
    else:
        prepare()
