"""Exact top-k strings with context-dependent bigram corrections on Han arcs."""
import argparse
from collections import Counter, defaultdict
import json
import time

import numpy as np
import torch

from general.check_denoise import paths
from general.check_keys import probe_groups
from general.span_search import Decoder


def cases(local):
    if local:
        from general.check_feedback import clean
        for r in clean():
            yield r["group"], r["left"], r["keys"], set(r["targets"])
    else:
        from general.check_dialogue import SNAPSHOT, read
        for r in read(SNAPSHOT):
            yield r["group"]+"-"+r["mode"], r["left"], r["keys"], set(r["targets"])
        for (group, mode), rows in probe_groups():
            for row in rows:
                yield "mixed-dev/"+group, "", row["raw"].lower(), {t.lower() for t in row["targets"]}


def evaluate(model, local):
    stats = defaultdict(Counter)
    rows = list(cases(local))
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        queries = [(l,k) for _,l,k,_ in batch]
        for (group,left,raw,gold), (scored,lp,pairs) in zip(batch,model.infer(queries),strict=True):
            old = [p[1] for p in paths(model.abc, raw, lp)]
            new = [p[1] for p in scored[:3]]
            for t in new:
                model.abc.align(left, raw, t)
            assert len(set(new)) == len(new)
            before, after = old[0] in gold, new[0] in gold
            seen, found = not gold.isdisjoint(old), not gold.isdisjoint(new)
            group_names = [group]
            if not local:
                group_names.append("mixed-dev" if group.startswith("mixed-dev/") else "dialogue-dev")
            for name in group_names:
                stats[name].update(n=1, old=int(before), new=int(after),
                                   gain=int(after and not before), lost=int(before and not after),
                                   old3=int(seen), new3=int(found), gain3=int(found and not seen),
                                   lost3=int(seen and not found))
    for name, counts in sorted(stats.items()):
        print(name, json.dumps(counts), flush=True)


def coverage(model):
    """Measure how many errors can be fixed by reordering existing paths alone."""
    rows = list(cases(False))
    stats = defaultdict(Counter)
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        for (group, _, _, gold), (ranked, _, _) in zip(
                batch, model.infer([(left, raw) for _, left, raw, _ in batch]), strict=True):
            names = [group, "mixed" if group.startswith("mixed-dev/") else "dialogue"]
            position = next((i for i, (_, t) in enumerate(ranked, 1) if t in gold), None)
            for key in names:
                stats[key].update(n=1, first=int(position == 1),
                                  lower=int(position is not None and position > 1),
                                  missing=int(position is None))
    for k, v in sorted(stats.items()):
        print(k, json.dumps(v))


def lookahead(model):
    """Replay real prefixes. Never pass the unseen keys to the encoder or lexicon."""
    from general.check_dialogue import SNAPSHOT, read

    rows = [r for r in read(SNAPSHOT)
            if r["mode"] == "full" and r["group"] in ("4-6", "7-10", "11-24")]
    queries = sorted({(r["left"], r["keys"][:end]) for r in rows
                      for end in range(2, len(r["keys"])+1, 2)}, key=lambda q: (len(q[1]), q))
    outputs = {}
    for start in range(0, len(queries), 32):
        batch = queries[start:start+32]
        for query, (ranked, _, _) in zip(batch, model.infer(batch), strict=True):
            outputs[query] = [text for _, text in ranked]

    stats = defaultdict(Counter)
    for row in rows:
        gold, = row["targets"]
        left, raw = row["left"], row["keys"]
        assert len(raw) == 2*len(gold) and all(not c.isascii() for c in gold)
        prefixes = [outputs[left, raw[:end]] for end in range(2, len(raw)+1, 2)]
        # Compare against the same key offsets even when a model copies some letters.
        def aligned(text):
            pos = 0
            mapping = {}
            for c in text:
                if not c.isascii():
                    mapping[pos] = c
                pos += 1 if c.isascii() else 2
            return mapping

        best = [aligned(paths[0]) for paths in prefixes]
        final = prefixes[-1][0] == gold
        for k in (0, 1, 2, 3, 4):
            counts = Counter(sentences=1, final=int(final))
            worst = 1
            for i, c in enumerate(gold):
                end = min(i+k, len(gold)-1)
                early, full = best[end].get(2*i), best[-1].get(2*i)
                counts.update(chars=1, correct=int(early == c), full_correct=int(full == c),
                              rescued=int(early != c and full == c), broken=int(early == c and full != c))
                if i+4 < len(gold):
                    counts.update(shared=1, shared_correct=int(early == c),
                                  shared_full=int(full == c), shared_changed=int(early != full))
                # On a fully correct final sentence, would this prefix have
                # survived every earlier cutoff in a top-1/2/8 shortlist?
                if final:
                    rank = next((j for j,t in enumerate(prefixes[end], 1)
                                 if t.startswith(gold[:i+1])), model.width+1)
                    worst = max(worst, rank)
            if final:
                for width in (1, 2, model.width):
                    counts["survive"+str(width)] = int(worst <= width)
            for group in ("all", row["group"]):
                stats[group, k].update(counts)
    for (group, k), values in sorted(stats.items()):
        print(group, k, json.dumps(values))


def bench(model):
    times = []
    for _, rows in probe_groups(6):
        for row in rows:
            raw = row["raw"].lower()
            for n in range(1, 1+min(32,len(raw))):
                start = time.perf_counter()
                model.trial("",raw[:n])
                times.append(1000*(time.perf_counter()-start))
    print("P50/P95",np.percentile(times[10:],[50,95]).round(2).tolist())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--lookahead", action="store_true")
    parser.add_argument("--mode", choices=["span","context","joint","direct","switch","deep", "rank"], default="joint")
    parser.add_argument("--left", default="")
    parser.add_argument("keys", nargs="*")
    args = parser.parse_args()
    torch.set_num_threads(1)
    model = Decoder(args.mode)
    if args.keys:
        for raw in args.keys:
            print(raw, *model.trial(args.left,raw))
    elif args.lookahead:
        lookahead(model)
    elif args.coverage:
        coverage(model)
    elif args.bench:
        bench(model)
    else:
        evaluate(model, args.local)
