"""Offline same-key distillation. No UI, personal logs or teacher at inference."""
from collections import Counter
import argparse
import json
import math
import os
from hashlib import sha256

import torch
from torch.nn import functional as F
from safetensors.torch import save_file, load_file

from general.key_actions import OUT, ROOT
from general.key_refine import load_refiner
from general.score import MODELS

DIR = OUT / "teacher-pilot"


def train_rows():
    # Preserve the original document and line. Use training dialogue only.
    pool = []
    for number, line in enumerate((ROOT / "data/corpus/lccc/social.tsv").open(), 1):
        split, keys, text, doc, _ = line.rstrip("\n").split("\t")
        if split == "train" and 6 <= len(text) <= 18:
            pool.append((sha256(("teacher|"+line).encode()).digest(), number, doc, keys, text))
    for digest, line, doc, keys, text in sorted(pool):
        n = min(len(text)-2, 2+digest[0]%5)
        a = digest[1]%(len(text)-n)+1
        yield dict(source="LCCC", style="dialogue", split="train", doc=doc, line=line,
                   left=text[max(0,a-8):a], keys=keys[2*a:2*(a+n)-digest[2]%2],
                   original=text[a:a+n])


def prepare(model, limit):
    from itertools import islice
    rows = iter(train_rows())
    seen = set()
    selected = []
    while len(selected) < limit:
        batch = list(islice(rows, 32))
        if not batch:
            break
        queries = [(r["left"], r["keys"]) for r in batch]
        for r, q, paths in zip(batch, queries, model.search(queries), strict=True):
            if q in seen or len(paths)<3 or paths[0][0]-paths[1][0] > 3:
                continue
            texts = list(dict.fromkeys([p[1] for p in paths]+[r["original"]]))
            if any(any(c.isascii() for c in s) for s in texts):
                continue
            try:
                for s in texts:
                    model.abc.align(*q, s)
            except ValueError:
                continue
            seen.add(q)
            selected.append(dict(r, candidates=texts))
            if len(selected) == limit:
                break
    with (DIR/"train.jsonl").open("w") as out, (DIR/"input.jsonl").open("w") as inputs:
        for row in selected:
            print(json.dumps(row, ensure_ascii=False), file=out)
            for text in row["candidates"]:
                print(json.dumps(dict(left=row["left"], text=text), ensure_ascii=False), file=inputs)
    print(len(selected), "ambiguous groups", sum(len(r["candidates"]) for r in selected), "candidates")


def read(path):
    with path.open() as src:
        for line in src:
            yield json.loads(line)


def review():
    scores = {}
    for name in ("4b", "9b"):
        scores[name] = {}
        for r in read(DIR/(name+".jsonl")):
            if r["model"] != MODELS[name][1]:
                raise ValueError("Unexpected teacher checkpoint")
            scores[name][r["left"], r["text"]] = r["nll"]
    counts = Counter()
    reviewed = []
    for row in read(DIR/"train.jsonl"):
        choices = row["candidates"]
        gold = choices.index(row["original"])
        counts.update(n=1, original_top1=int(gold == 0), injected=int(gold >= 3))
        # Same left context and Han length. Keep scores separate by revision.
        teachers = {}
        for name, table in scores.items():
            logits = torch.tensor([-table[row["left"], t] for t in choices])
            counts[name] += int(logits.argmax() == gold)
            teachers[name] = (logits/2).softmax(0).tolist()
        winners = [max(range(len(p)), key=p.__getitem__) for p in teachers.values()]
        if winners == [gold, gold]:
            status = "consistent"
        elif winners[0] == winners[1]:
            status = "both_disagree_with_source"
        else:
            status = "split"
        counts[status] += 1
        reviewed.append(dict(row, status=status, teacher=teachers))
    with (DIR/"review.jsonl").open("w") as out:
        for r in reviewed:
            print(json.dumps(r, ensure_ascii=False), file=out)
    print("source matches, training only", dict(counts))
    return reviewed


def audit(collect):
    # Right context is restricted to offline source review, never student features.
    groups = {r["line"]:r for r in read(DIR/"review.jsonl")
              if r["status"] == "both_disagree_with_source"}
    prompts = []
    for i, line in enumerate((ROOT/"data/corpus/lccc/social.tsv").open(), 1):
        if i not in groups:
            continue
        r = groups[i]
        split, keys, text, doc, _ = line.rstrip("\n").split("\t")
        digest = sha256(("teacher|"+line).encode()).digest()
        n = len(r["original"])
        start = digest[1]%(len(text)-n)+1
        assert split == "train" and r["doc"] == doc and text[start:start+n] == r["original"]
        assert keys[2*start:2*start+len(r["keys"])] == r["keys"]
        r["full_left"], r["right"] = text[:start], text[start+n:]
        r["sentences"] = [text[:start]+s+text[start+n:] for s in r["candidates"]]
        if r["right"]:
            prompts.extend(r["sentences"])
    if not collect:
        with (DIR/"audit-input.jsonl").open("w") as out:
            for s in dict.fromkeys(prompts):
                print(json.dumps(dict(text=s), ensure_ascii=False), file=out)
        print(len(groups), "disputed", len(set(prompts)), "sentences to review")
        return
    scores = {r["text"]:r["nll"] for r in read(DIR/"audit-9b.jsonl")
              if r["model"] == MODELS["9b"][1]}
    counts = Counter()
    with (DIR/"audit.jsonl").open("w") as out:
        for r in groups.values():
            status = "no_right_context"
            if r["right"]:
                values = [scores[s] for s in r["sentences"]]
                r["full_choice"] = r["candidates"][values.index(min(values))]
                status = "supports_source" if r["full_choice"] == r["original"] else "still_disputed"
            r["audit_status"] = status
            counts[status] += 1
            print(json.dumps(r, ensure_ascii=False), file=out)
    print(dict(counts))


def features(model, lex, row, scores):
    left, raw = row["left"], row["keys"]
    vectors = []
    for text in row["candidates"]:
        steps = model.abc.align(left, raw, text)
        starts = [j-min(len(left),32)-1 for j, _, _, _ in steps]
        lp = [scores[j, slot+1].item() for j, (_, _, _, slot) in zip(starts, steps, strict=True)]
        pairs = [math.log1p(lex.get(a+b, 0)) for a,b in zip(text, text[1:])]
        join = math.log1p(lex.get(left[-1:]+text[0], 0))
        # All compared paths have the same Han alignment, so CONT cancels.
        vectors.append([sum(lp), min(lp), lp[-1], sum(pairs)/10, max(pairs, default=0)/10,
                        sum(f>0 for f in pairs), join/10, pairs[-1]/10 if pairs else 0])
    x = torch.tensor(vectors)
    return x-x[0]


def extract(model, lex, rows, training):
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        out = model.search([(r["left"], r["keys"]) for r in batch], with_scores=True)
        for r, (ranked, lp) in zip(batch, out, strict=True):
            if not training:
                r = dict(r, candidates=[p[1] for p in ranked])
                if any(c.isascii() for t in r["candidates"] for c in t):
                    yield r, None
                    continue
            yield r, features(model, lex, r, lp)


def distill(batch, teacher):
    # Fit a shared linear reranker with a prior towards the original model.
    x = torch.zeros(len(batch), 4, 8)
    target = torch.zeros(len(batch), 4)
    mask = torch.zeros_like(target, dtype=torch.bool)
    for i, (r, vec) in enumerate(batch):
        n = len(vec)
        x[i,:n] = vec
        mask[i,:n] = True
        target[i,r["candidates"].index(r["original"])] = 1
        if teacher:
            target[i,:n] = .5*target[i,:n] + .5*torch.tensor(r["teacher"][teacher])
    prior = torch.tensor([1.,0.,0.,0.,0.,0.,0.,0.])
    weight = torch.nn.Parameter(prior.clone())
    opt = torch.optim.LBFGS([weight], max_iter=60, line_search_fn="strong_wolfe")

    def objective():
        opt.zero_grad()
        logits = (x @ weight).masked_fill(~mask, -1e6)
        loss = F.cross_entropy(logits, target) + .02*(weight-prior).square().sum()
        loss.backward()
        return loss

    opt.step(objective)
    path = DIR/((teacher or "source")+".safetensors")
    save_file({"weight":weight.detach()}, path)
    return load_file(path)["weight"]


def pilot(model):
    from general.check_dialogue import SNAPSHOT
    rows = review()
    dev = list(read(SNAPSHOT))
    train_queries = {(r["left"],r["keys"]) for r in rows}
    assert not train_queries.intersection((r["left"],r["keys"]) for r in dev)
    lex = {w: f for w,_,f in model.head.words.lex.pairs}
    train = list(extract(model, lex, [r for r in rows if r["status"] == "consistent"], True))
    validation = list(extract(model, lex, dev, False))
    for name in (None, "4b", "9b"):
        weight = distill(train, name)
        stats = Counter()
        for row, vec in validation:
            choices = row["candidates"]
            index = 0 if vec is None else int((vec @ weight).argmax())
            before = choices[0] in row["targets"]
            after = choices[index] in row["targets"]
            stats.update(n=1, baseline=int(before), first=int(after), gained=int(after and not before),
                         lost=int(before and not after), changed=int(index!=0))
        print(name or "source", dict(stats))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["prepare", "pilot", "audit-input", "audit"])
    parser.add_argument("--limit", type=int, default=256)
    args = parser.parse_args()
    os.umask(0o077)
    DIR.mkdir(exist_ok=True)
    torch.set_num_threads(1)
    torch.manual_seed(17)
    if args.step == "prepare":
        prepare(load_refiner("large"), args.limit)
    elif args.step == "pilot":
        pilot(load_refiner("large"))
    else:
        audit(args.step == "audit")
