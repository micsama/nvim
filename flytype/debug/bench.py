"""Replay complete sentences in CursorCheck. Use --rows for a single diagnostic set."""
import argparse
import collections
import json
from math import log1p
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def cases(path):
    if path:
        return [dict(r, set=path.stem) for r in map(json.loads, path.open())]
    rows = [dict(r, set="test") for r in map(json.loads, (ROOT/"private/benchmark-v1/joint-test.jsonl").open())]
    domain = collections.defaultdict(list)
    for r in map(json.loads, (ROOT/"private/domains-v1/dev.jsonl").open()):
        domain[r["group"]].append(r)
    rng = random.Random(3)
    for group in domain.values():
        rows.extend(dict(r, set="domain") for r in rng.sample(group, min(1500, len(group))))
    return rows


def decode(rows, resources):
    query = "".join(f"{r['left']}\t{r['keys']}\n" for r in rows)
    out = subprocess.run([str(ROOT/"build/CursorCheck"), resources, "--decode"],
                         input=query, stdout=subprocess.PIPE, text=True, check=True)
    return map(json.loads, out.stdout.splitlines())


def replay(rows, resources):
    stats = collections.defaultdict(collections.Counter)
    for r, choices in zip(rows, decode(rows, resources), strict=True):
        groups = [r["group"], "全部"]
        if r["set"] == "test":
            groups.append("半码" if len(r["keys"]) % 2 else "全码")
        for group in groups:
            stats[r["set"] + ":" + group].update(
                n=1, first=int(bool(choices) and choices[0] in r["targets"]),
                three=int(any(c in r["targets"] for c in choices[:3])))
    return stats


def mixed_cases():
    for row in map(json.loads, (ROOT/"private/mixed-v1/dev.jsonl").open()):
        keys = row["raw"].lower()
        if keys.isascii() and keys.isalpha() and len(keys) <= 48:
            yield dict(group=row["group"], set="mixed-dev", left="", keys=keys,
                       targets=[t.lower() for t in row["targets"]])


def english_dictionary(resources, dictionary):
    """Try independent spelling evidence without changing any installed resources."""
    base = Path(resources).resolve()
    config = json.loads((base/"joint.json").read_text())
    extra = {w for w in dictionary.read_text().splitlines()
             if w.isascii() and w.isalpha() and w.islower() and 5 <= len(w) <= 24}
    extra.difference_update(config["english"])
    # The training table starts at three occurrences. The external list has no counts.
    config["english"].update(dict.fromkeys(sorted(extra), log1p(3)/5))
    groups = collections.defaultdict(collections.Counter)
    rows = []
    for r in mixed_cases():
        groups[r["group"]]["n"] += 1
        s = r["keys"]
        # Only strings containing a new span can change Transducer.hints.
        if any(s[i:j] in extra for i in range(len(s)-4)
               for j in range(i+5, min(len(s), i+24)+1)):
            rows.append(r)
    print(resources, "新增词", len(extra), "需回放", len(rows), flush=True)
    with TemporaryDirectory() as folder:
        dest = Path(folder)
        for path in (*base.glob("*.bin"), base/"readings.json", base/"public.tsv"):
            (dest/path.name).symlink_to(path)
        (dest/"joint.json").write_text(json.dumps(config, ensure_ascii=False))
        for r, old, new in zip(rows, decode(rows, base), decode(rows, dest), strict=True):
            targets = set(r["targets"])
            a = bool(targets.intersection(old[:1]))
            b = bool(targets.intersection(new[:1]))
            groups[r["group"]].update(checked=1, first_before=int(a), first_after=int(b),
                                     gained=int(b and not a), lost=int(a and not b))
    for key, values in sorted(groups.items()):
        print(key, dict(values))


def usage(resources):
    """Measure extra actions and memory in isolated engines, without the live log."""
    from training.eval.lex_metrics import PROBE, at_offset

    rows = list(map(json.loads, PROBE.open()))
    new = [(r[5], r[4]) for r in rows if r[0] == "han"]
    examples = [r for r in rows if r[0] in ("han", "conflict")]
    queries = []
    for group, left, raw, _, word, code, _ in examples:
        if group == "conflict":
            (code, word), = [(k, t) for k, t in new if k in raw]
        queries.append(f"{code}\t{word}\t{left}\t{raw}\n")
    out = subprocess.run([ROOT/"build/CursorCheck", resources, "--memory"],
                         input="".join(queries), stdout=subprocess.PIPE, text=True, check=True)
    memory = collections.defaultdict(collections.Counter)
    for row, result in zip(examples, map(json.loads, out.stdout.splitlines()), strict=True):
        group, _, _, gold, word, _, start = row
        for stage, choices in result.items():
            first = choices[0]
            stats = memory[group, stage]
            stats.update(n=1, sentence=int(first == gold))
            if word:
                stats["term"] += at_offset(first, word, start)
    for key, stats in sorted(memory.items()):
        print(key, dict(stats), flush=True)

    groups = collections.defaultdict(list)
    for r in map(json.loads, (ROOT/"private/benchmark-v1/joint-dev.jsonl").open()):
        groups[r["group"], len(r["keys"]) % 2].append((r["left"], r["keys"], *r["targets"]))
    rng = random.Random(206)
    total = collections.Counter()
    for key, group in sorted(groups.items()):
        subset = rng.sample(group, min(120, len(group)))
        query = "".join("\t".join(item)+"\n" for item in subset)
        proc = subprocess.run([ROOT/"build/Effort", resources, "--trajectory"], input=query,
                              stdout=subprocess.PIPE, text=True, check=True)
        stats = collections.Counter()
        for _, line in zip(subset, proc.stdout.splitlines(), strict=True):
            _, _, first, picks, tabs, ok, regressions = map(int, line.split())
            stats.update(n=1, first=first, picks=picks, tabs=tabs, ok=ok,
                         prefix_lost=int(regressions > 0), regressions=regressions,
                         extra=picks+tabs-1 if ok else 0)
        total.update(stats)
        print(key, dict(stats), flush=True)
    print("全部", dict(total))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resources", nargs="+")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--usage", action="store_true", help="python -m debug.bench --usage (needs build/Effort)")
    mode.add_argument("--mixed", action="store_true", help="lowercase ASCII keys, at most 48")
    mode.add_argument("--english-dict", type=Path, help="compare independent English hints on mixed-dev")
    mode.add_argument("--rows", type=Path, help="JSONL with group, left, keys and targets")
    args = parser.parse_args()
    if args.english_dict:
        for root in args.resources:
            english_dictionary(root, args.english_dict)
        raise SystemExit
    if args.usage:
        for root in args.resources:
            print(root)
            usage(root)
        raise SystemExit
    rows = list(mixed_cases()) if args.mixed else cases(args.rows)
    results = [replay(rows, root) for root in args.resources]
    print("分组", "数量", *(f"首选{k}\t前三{k}" for k in range(len(results))), sep="\t")
    for group in sorted(results[0]):
        n = results[0][group]["n"]
        print(group, n, *(f"{s[group][key]/n:.2%}" for s in results for key in ("first", "three")), sep="\t")
