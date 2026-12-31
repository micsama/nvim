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


def development(per_group=1000):
    """Keep each full input and its half-code counterpart together."""
    full = collections.defaultdict(list)
    half = {}
    for r in map(json.loads, (ROOT/"private/benchmark-v1/joint-dev.jsonl").open()):
        r["set"] = "dev"
        if len(r["keys"]) % 2:
            half[r["group"], r["left"], r["keys"]] = r
        else:
            full[r["group"]].append(r)
    rng = random.Random(206)
    for group, rows in sorted(full.items()):
        for r in rng.sample(rows, per_group):
            yield r
            yield half[group, r["left"], r["keys"][:-1]]


def decode(rows, resources):
    query = "".join(f"{r['left']}\t{r['keys']}\n" for r in rows)
    out = subprocess.run([str(ROOT/"build/CursorCheck"), resources, "--decode"],
                         input=query, stdout=subprocess.PIPE, text=True, check=True)
    return map(json.loads, out.stdout.splitlines())


def replay(rows, resources):
    stats = collections.defaultdict(collections.Counter)
    for r, choices in zip(rows, decode(rows, resources), strict=True):
        groups = [r["group"], "全部"]
        if r["set"] in ("test", "dev"):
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


def trace_input():
    # 144 Chinese, 32 mixed and 16 English. Include deletions and corrections.
    rng = random.Random(206)
    rows = list(development(24))
    for group, n in (("mixed", 32), ("english", 16)):
        rows.extend(rng.sample([r for r in mixed_cases() if r["group"] == group], n))
    for i, row in enumerate(rows):
        raw = row["keys"]
        if i % 2 == 0 and len(raw) >= 6:
            k = len(raw)//2
            raw = raw[:k]+"<<"+raw[k-2:k]+"z<"+raw[k:]
        yield row["left"]+"\t"+raw+"\n"


def compare_traces(resources, programs, paced=False):
    """Time both native binaries on identical events, in opposite orders."""
    import numpy as np

    # Keep complete full/half pairs, one in four, for the slower paced replay.
    payload = "".join(r for i, r in enumerate(trace_input()) if not paced or i//2 % 4 == 0)
    flags = ["--trace", "--paced"] if paced else ["--trace"]
    print("sequences", payload.count("\n"), "gap ms", 50 if paced else 0, flush=True)
    count = sum(len(r.split("\t")[1]) for r in payload.splitlines())
    expected = None
    timings = collections.defaultdict(list)
    for i in (0, 1, 1, 0):
        proc = subprocess.run([programs[i], resources, *flags], input=payload,
                              stdout=subprocess.PIPE, text=True, check=True)
        rows = []
        for line in proc.stdout.splitlines():
            size, elapsed, choices = line.split("\t")
            rows.append((size, choices))
            timings[i, "1-14" if int(size) <= 14 else "15+"].append(float(elapsed))
        if len(rows) != count:
            raise ValueError(f"expected {count} frames, got {len(rows)}")
        if expected is None:
            expected = rows
        changed = sum(a != b for a, b in zip(expected, rows, strict=True))
        print(programs[i], "events", count, "changed rows", changed, flush=True)
        if changed:
            raise ValueError("candidate rows differ")
    for (i, length), values in sorted(timings.items()):
        print(programs[i], length, len(values), "P50/P95 ms", np.percentile(values, [50, 95]).round(3))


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


def identifiers(base, trial):
    """Only replay inputs whose features could change when adding identifier parts."""
    rows = list(mixed_cases())
    rows.extend(map(json.loads, (ROOT/"private/identifier-parts/dev.jsonl").open()))
    hits = subprocess.run([ROOT/"build/CursorCheck", trial, "--identifier-hits"],
                          input="".join(r["keys"]+"\n" for r in rows),
                          text=True, stdout=subprocess.PIPE, check=True)
    stats = collections.defaultdict(collections.Counter)
    selected = []
    for r, offset in zip(rows, map(int, hits.stdout.splitlines()), strict=True):
        group = stats[r["group"]]
        group.update(n=1, hits=int(offset >= 0))
        if offset >= 0 or r["group"] in ("english", "identifier"):
            selected.append(r)
    for r, old, new in zip(selected, decode(selected, base), decode(selected, trial), strict=True):
        targets = set(r["targets"])
        a, b = (bool(targets.intersection(row[:1])) for row in (old, new))
        stats[r["group"]].update(checked=1, first_before=int(a), first_after=int(b),
                                 gained=int(b and not a), lost=int(a and not b))
    for group, counts in sorted(stats.items()):
        print(group, dict(counts))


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
    mode.add_argument("--dev", action="store_true", help="6,000 paired full and half inputs from joint-dev")
    mode.add_argument("--trace", type=Path, nargs=2, metavar=("BASE", "TRIAL"),
                      help="compare two Profile binaries on every keystroke")
    parser.add_argument("--paced", action="store_true",
                        help="with --trace, take one in four pairs and pause 50 ms between keys")
    mode.add_argument("--mixed", action="store_true", help="lowercase ASCII keys, at most 48")
    mode.add_argument("--english-dict", type=Path, help="compare independent English hints on mixed-dev")
    mode.add_argument("--identifiers", action="store_true", help="same model, without and with English parts")
    mode.add_argument("--rows", type=Path, help="JSONL with group, left, keys and targets")
    args = parser.parse_args()
    if args.paced and not args.trace:
        parser.error("--paced requires --trace")
    if args.identifiers:
        if len(args.resources) != 2:
            parser.error("--identifiers needs a baseline and its variant with English parts")
        identifiers(*args.resources)
        raise SystemExit
    if args.trace:
        for root in args.resources:
            compare_traces(root, args.trace, args.paced)
        raise SystemExit
    if args.english_dict:
        for root in args.resources:
            english_dictionary(root, args.english_dict)
        raise SystemExit
    if args.usage:
        for root in args.resources:
            print(root)
            usage(root)
        raise SystemExit
    if args.dev:
        rows = list(development())
    elif args.mixed:
        rows = list(mixed_cases())
    else:
        rows = cases(args.rows)
    results = [replay(rows, root) for root in args.resources]
    print("分组", "数量", *(f"首选{k}\t前三{k}" for k in range(len(results))), sep="\t")
    for group in sorted(results[0]):
        n = results[0][group]["n"]
        print(group, n, *(f"{s[group][key]/n:.2%}" for s in results for key in ("first", "three")), sep="\t")
