"""Frozen personal replay and a separate LCCC public control."""
import argparse
import json
import os
import random
import subprocess
from general.eval import Predictor, ROOT, direct
from general.review import OUT, read

DIR = OUT / "4b"
SNAPSHOT = DIR / "regression.jsonl"


def public():
    lines = (ROOT / "data/corpus/lccc/test.tsv").read_text().splitlines()
    rng = random.Random(17)
    for line in rng.sample(lines, 200):
        _, keys, text = line.split("\t")
        start = rng.randrange(1, len(text))
        yield dict(group="lccc", left=text[:start][-8:], keys=keys[2*start:], target=text[start:])


def freeze():
    pool = {}
    manual = {}
    for r in read(DIR / "ranked.jsonl"):
        if r["edited"]:
            continue
        key = r["left"], r["keys"]
        if r["manual"]:
            manual.setdefault(key, set()).add(r["committed"])
            group = "agreed" if r["suggestion"] == r["committed"] else "manual"
            pool[key] = dict(group=group, left=key[0], keys=key[1], target=r["committed"])
        elif r["gap"] >= 3:
            pool.setdefault(key, dict(group="provisional", left=key[0], keys=key[1], target=r["suggestion"]))
    conflicts = {k for k, values in manual.items() if len(values) > 1}
    for key in conflicts:
        pool.pop(key)
    print("excluded conflicting manual targets", len(conflicts))
    if not pool:
        raise SystemExit("Run general.review first")
    for r in read(DIR / "reported.jsonl"):
        key = r["left"], r["keys"]
        if key not in conflicts and (key not in pool or pool[key]["group"] == "provisional"):
            pool[key] = dict(group="reported",left=key[0],keys=key[1],target=r["target"])
    for note in read(DIR / "annotations-v1.jsonl"):
        key = note["left"], note["keys"]
        if note["status"] == "multiple":
            pool[key] = dict(group="multiple",left=key[0],keys=key[1],answers=note["answers"])
        elif note["status"] in ("skip", "unknown", "mixed"):
            pool.pop(key, None)
    for r in read(DIR / "confirmed.jsonl"):
        pool[r["left"], r["keys"]] = dict(group="confirmed",left=r["left"],keys=r["keys"],target=r["target"])
    tmp = SNAPSHOT.with_suffix(".tmp")
    with tmp.open("w") as f:
        for r in [*pool.values(), *public()]:
            print(json.dumps(r,ensure_ascii=False),file=f)
    tmp.replace(SNAPSHOT)


def report(checkpoint):
    model = Predictor(checkpoint)
    for group in ("confirmed","multiple","reported","agreed","manual","provisional","lccc"):
        ranks = []
        for r in read(SNAPSHOT):
            if r["group"] != group:
                continue
            raw = direct(model.scores(r["keys"],r["left"]))
            answers = r["answers"] if group == "multiple" else [r["target"]]
            ranks.append(next((i for i,t in enumerate(raw,1) if t in answers),10))
        print(group,len(ranks),"top1/3/9",[sum(i<=n for i in ranks) for n in (1,3,9)])


def calibrate():
    model = Predictor("cursor-v2")
    rows = list(public())
    inputs = DIR / "public-inputs.jsonl"
    cache = DIR / "public-scores.jsonl"
    with inputs.open("w") as f:
        for r in rows:
            r["raw"] = direct(model.scores(r["keys"], r["left"]))
            for t in r["raw"]:
                print(json.dumps(dict(left=r["left"],text=t), ensure_ascii=False), file=f)
    subprocess.run([ROOT/"private/scorer/bin/python", ROOT/"general/score.py",
                    inputs, "-o", cache, "--size","4b"],check=True)
    scores = {(r["left"],r["text"]): r["nll"] for r in read(cache)}
    for r in rows:
        costs = {t:scores[r["left"],t] for t in r["raw"]}
        if costs:
            r["suggestion"] = min(costs,key=costs.get)
            r["gap"] = costs[r["raw"][0]]-min(costs.values())
    valid = [r for r in rows if r["raw"]]
    print("public",len(rows),"scored",len(valid),"original correct",
          sum(r["raw"][0]==r["target"] for r in valid),
          "4b correct",sum(r["suggestion"]==r["target"] for r in valid))
    for gap in (0,3,5):
        changes = [r for r in valid if r["gap"]>gap]
        print("gap >",gap,"changes",len(changes),
              "fixed",sum(r["suggestion"]==r["target"] for r in changes),
              "spoiled",sum(r["raw"][0]==r["target"] for r in changes))


def long_context(checkpoint):
    model = Predictor(checkpoint)
    lines = (ROOT / "data/corpus/lccc/test.tsv").read_text().splitlines()
    results = []
    for line in lines:
        _, keys, text = line.split("\t")
        if len(text) < 14:
            continue
        left, target = text[:-4], text[-4:]
        results.append([direct(model.scores(keys[-8:],left[-n:]),1)==[target] for n in (8,16)])
    print("LCCC final four",len(results),"8/16 context",*[sum(x) for x in zip(*results)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze",action="store_true")
    parser.add_argument("--calibrate",action="store_true")
    parser.add_argument("checkpoint",nargs="?",default="cursor-v2")
    args = parser.parse_args()
    os.umask(0o077)
    DIR.mkdir(parents=True,exist_ok=True)
    if args.calibrate:
        calibrate()
    if args.freeze:
        freeze()
    if SNAPSHOT.exists():
        report(args.checkpoint)
        long_context(args.checkpoint)
    elif not args.calibrate:
        parser.error("create the snapshot with --freeze first")
