"""Full-sentence replay: independent test set plus a per-domain sample, several builds side by side.

python debug/bench.py <Resources> [<Resources> ...]
Prints first-choice and top-3 rates by group. Needs build/CursorCheck.
"""
import collections, json, random, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
rows = [dict(json.loads(l), set="test") for l in (root/"private/benchmark-v1/joint-test.jsonl").open()]
domain = collections.defaultdict(list)
for l in (root/"private/domains-v1/dev.jsonl").open():
    r = json.loads(l)
    domain[r["group"]].append(r)
rng = random.Random(3)
for v in domain.values():
    rows += [dict(r, set="domain") for r in rng.sample(v, min(1500, len(v)))]
query = "".join(f"{r['left']}\t{r['keys']}\n" for r in rows)
dirs = sys.argv[1:]
outs = []
for d in dirs:
    out = subprocess.run([str(root/"build/CursorCheck"), d, "--decode"], input=query,
                         capture_output=True, text=True, check=True).stdout.splitlines()
    outs.append([json.loads(o) for o in out])
stat = collections.defaultdict(lambda: [[0, 0, 0] for _ in dirs])
for i, r in enumerate(rows):
    groups = [r["set"]+":全部", r["set"]+":"+r["group"]]
    if r["set"] == "test":
        groups.append("test:" + ("半码" if len(r["keys"]) % 2 else "全码"))
    for k, out in enumerate(outs):
        c = out[i]
        for g in groups:
            s = stat[g][k]
            s[0] += 1
            s[1] += bool(c) and c[0] in r["targets"]
            s[2] += any(x in r["targets"] for x in c[:3])
print("分组\t数量\t" + "\t".join(f"首选{k}\t前三{k}" for k in range(len(dirs))))
for g in sorted(stat):
    n = stat[g][0][0]
    print(g, n, *[f"{s[j]/n:.2%}" for s in stat[g] for j in (1, 2)], sep="\t")
