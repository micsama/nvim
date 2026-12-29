"""Separate public generalization, personal replay and in-training poetry recall."""
import json
import random
from general.eval import ROOT, Predictor, direct
from general.eval_cursor import records, spans
from general.regression import DIR
from general.review import read


def cases(poetry=True):
    public = list(records())
    for k,t in public:
        yield "public-full","",k,t
    for left,k,t in spans(public):
        yield "public-span",left,k,t
        yield "public-half",left,k[:-1],t
    for r in read(DIR/"audit-v1.jsonl"):
        if r["review"] in ("accept","correct"):
            yield "reviewed-errors",r["left"],r["keys"],r["review_target"]
    for r in read(DIR/"ranked.jsonl"):
        if not r["manual"] and not r["edited"] and r["raw"][0]==r["suggestion"]:
            yield "weak-preservation",r["left"],r["keys"],r["raw"][0]
    if not poetry:
        return
    rng = random.Random(17)
    sample = []
    for i,line in enumerate((ROOT/"data/corpus/poetry.tsv").open()):
        j = i if i < 1000 else rng.randrange(i+1)
        if j >= 1000:
            continue
        _,keys,text = line.rstrip().split("\t")
        if i < 1000:
            sample.append((keys,text))
        else:
            sample[j] = (keys,text)
    for k,t in sample:
        yield "seen-poetry","",k,t


def report(path, rows):
    model = Predictor(path)
    results = {}
    for group,left,k,t in rows:
        scores = results.setdefault(group,dict(total=0,top1=0,top3=0,top9=0))
        scores["total"] += 1
        pool = direct(model.scores(k,left))
        for n in (1,3,9):
            scores[f"top{n}"] += t in pool[:n]
    return results


if __name__ == "__main__":
    import sys
    from pathlib import Path
    rows = list(cases())
    for path in sys.argv[1:]:
        print(path,json.dumps(report(Path(path).resolve(),rows)),flush=True)
