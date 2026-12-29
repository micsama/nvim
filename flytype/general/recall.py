"""Compare candidate recall on a fixed personal and public test snapshot."""
from general.regression import SNAPSHOT, read, Predictor, ROOT, direct


def compare():
    old = Predictor("cursor-v2")
    new = Predictor(ROOT / "private/cursor-expanded")
    for group in ("reported", "agreed", "manual", "lccc"):
        ranks = []
        for r in read(SNAPSHOT):
            if r["group"] != group:
                continue
            pools = [direct(m.scores(r["keys"],r["left"]),128) for m in (old,new)]
            ranks.append([p.index(r["target"])+1 if r["target"] in p else 129 for p in pools])
        print(group, len(ranks), "cursor-v2 expanded union")
        for n in (1,9,32,128):
            print(n, sum(x<=n for x,y in ranks), sum(y<=n for x,y in ranks),
                  sum(min(pair)<=n for pair in ranks))




def rerank():
    import json
    import subprocess
    from general.regression import DIR

    model = Predictor(ROOT / "private/cursor-expanded")
    rows = [r for r in read(SNAPSHOT) if r["group"] != "provisional"]
    for r in rows:
        r["pool"] = direct(model.scores(r["keys"], r["left"]), 32)

    def cached():
        return {(s["left"], s["text"]): s["nll"] for name in ("scores", "public-scores", "wide-scores")
                for s in read(DIR / (name + ".jsonl"))}

    scores = cached()
    inputs = DIR / "wide-inputs.jsonl"
    missing = {(r["left"], t) for r in rows for t in r["pool"]} - scores.keys()
    if missing:
        with inputs.open("w") as f:
            for left, t in sorted(missing, key=lambda x: (len(x[0])+len(x[1]), x)):
                print(json.dumps(dict(left=left, text=t), ensure_ascii=False), file=f)
        subprocess.run([ROOT/"private/scorer/bin/python", ROOT/"general/score.py", inputs,
                        "-o", DIR/"wide-scores.jsonl", "--size", "4b", "--batch", "8"], check=True)
        scores = cached()

    for group in dict.fromkeys(r["group"] for r in rows):
        cases = [r for r in rows if r["group"] == group]
        for n in (9, 32):
            hits = fixed = spoiled = changed = 0
            for r in cases:
                pool = r["pool"][:n]
                if not pool:
                    continue
                costs = [scores[r["left"], t] for t in pool]
                best = costs.index(min(costs))
                target = r["target"]
                hits += pool[best] == target
                if costs[0]-costs[best] >= 3:
                    changed += 1
                    fixed += pool[best] == target
                    spoiled += pool[0] == target
            print(group, len(cases), n, "best", hits, "gap>=3", changed, "fixed", fixed, "spoiled", spoiled)


if __name__ == "__main__":
    import argparse
    import os
    parser = argparse.ArgumentParser()
    parser.add_argument("--rerank", action="store_true")
    os.umask(0o077)
    if parser.parse_args().rerank:
        rerank()
    else:
        compare()
