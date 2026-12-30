"""Paired replay of the installed IME and the parallel trial. Keep test opt-in."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import subprocess

import torch

from general.check_dialogue import DEV, RES, SNAPSHOT, predict, read
from general.check_span import cases
from general.span_search import Decoder
from general.typing_test import BUILD


def order(row):
    return sha256((row["left"]+"|"+row["keys"]).encode()).digest()


def test_rows(split="test"):
    # Sample sentences before scoring, then replay the same targets in both modes.
    pools = defaultdict(list)
    for row in read(DEV/"test.jsonl"):
        if len(row["keys"])%2 == 0:
            pools[row["group"]].append(row)
    start = {"test": 0, "confirm": 200, "fresh": 400}[split]
    for _, rows in sorted(pools.items()):
        for r in sorted(rows, key=order)[start:start+200]:
            yield dict(r, mode="full")
            yield dict(r, mode="half",keys=r["keys"][:-1])
    if split == "confirm":
        return
    mixed = defaultdict(list)
    for r in read(DEV.parent/"mixed-v1/test.jsonl"):
        if r["group"] != "han" and r["raw"].isalpha():
            mixed[r["group"]].append(dict(group=r["group"], mode="script", left="",
                                         keys=r["raw"].lower(),targets=[s.lower() for s in r["targets"]]))
    for rows in mixed.values():
        ordered = sorted(rows, key=order)
        if split == "test":
            yield from ordered[:200]
        else:
            used = {r["keys"] for r in ordered[:200]}
            fresh = []
            for row in ordered[200:]:
                if row["keys"] not in used:
                    fresh.append(row)
                    used.add(row["keys"])
                if len(fresh) == 200:
                    break
            yield from fresh


def development():
    yield from read(SNAPSHOT)
    for group,left,keys,targets in cases(False):
        if group.startswith("mixed-dev/") and keys.isalpha():
            yield dict(group=group, mode="script",left=left,keys=keys,targets=list(targets))


def replay(rows, decoder):
    stats = defaultdict(Counter)
    native = predict(RES, rows)
    # Compare complete strings separately. The native visible row reserves slots for prefixes.
    zh = [r for r in rows if r["mode"] != "script"]
    payload = "".join(r["left"]+"\t"+r["keys"]+"\n" for r in zh)
    result = subprocess.run([BUILD/"CursorCheck", RES, "--decode"], input=payload,
                            text=True, capture_output=True,check=True)
    full = [json.loads(s) for s in result.stdout.splitlines()]
    assert len(full)==len(zh) and len(native)==len(rows)
    full = iter(full)
    for i in range(0,len(rows),32):
        part = rows[i:i+32]
        queries = [(r["left"],r["keys"]) for r in part]
        outputs = decoder.infer(queries)
        for r, a, (ranked,_,_) in zip(part,native[i:i+32],outputs,strict=True):
            b = [t for _,t in ranked[:3]]
            raw = r["keys"]
            # Whole-word additions can move a known English spelling to #2.
            if raw in decoder.lex.english and b[0]!=raw:
                b = list(dict.fromkeys([b[0],raw,*b[1:]]))[:3]
            mode = r["mode"]
            gold = set(r["targets"])
            if mode == "script":
                a = [s.lower() for s in a]
            first, second = not gold.isdisjoint(a[:1]), b[0] in gold
            names = [r["group"]+"/"+mode]
            if mode != "script":
                names.extend(["zh", "zh/"+mode])
                complete = next(full)
            else:
                names.append("letters")
                complete = None
            for key in names:
                stats[key].update(n=1, a=int(first), b=int(second), gain=int(second and not first),
                                  lost=int(first and not second), a3=int(not gold.isdisjoint(a)),
                                  b3=int(not gold.isdisjoint(b)))
                if complete is not None:
                    stats[key]["complete3"] += int(not gold.isdisjoint(complete))
    for k,counts in sorted(stats.items()):
        print(k, json.dumps(counts),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev","test","confirm","fresh","local"),default="dev")
    parser.add_argument("--mode", choices=["joint", "direct", "switch", "deep", "rank"], default="joint")
    args = parser.parse_args()
    torch.set_num_threads(1)
    if args.split == "local":
        from general.check_feedback import clean
        rows = clean()
    else:
        rows = list(development() if args.split == "dev" else test_rows(args.split))
    mode = args.mode
    checkpoint = json.loads((RES / "syllables.json").read_text())["checkpoint"]
    print(args.split, checkpoint, mode, len(rows), flush=True)
    replay(rows, Decoder(mode))
