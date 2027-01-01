"""Replay complete sentences in CursorCheck. Use --rows for a single diagnostic set."""
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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


def decode(rows, resources, mode="--decode"):
    query = "".join(f"{r['left']}\t{r['keys']}\n" for r in rows)
    out = subprocess.run([str(ROOT/"build/CursorCheck"), resources, mode],
                         input=query, stdout=subprocess.PIPE, text=True, check=True)
    return map(json.loads, out.stdout.splitlines())


def fixed(resources):
    """Replay the documented regression table, including on a Mac without training data."""
    doc = (ROOT/"docs/TASKS.md").read_text()
    table = doc.split("| 前文 | 按键 | 期望 |", 1)[1].split("\n\n", 1)[0]
    rows = []
    for line in table.splitlines()[2:]:
        left, keys, want = (cell.strip() for cell in line.split("|")[1:4])
        rows.append(dict(left="" if left == "（空）" else left, keys=keys.strip("`"), want=want))
    print("前文\t按键\t期望\t完整首选\t完整名次\t显示首选\t显示名次")
    hits = collections.Counter()
    for row, full, shown in zip(rows, decode(rows, resources), decode(rows, resources, "--predict"), strict=True):
        values = [row["left"], row["keys"], row["want"]]
        for name, candidates in (("完整", full), ("显示", shown)):
            rank = candidates.index(row["want"])+1 if row["want"] in candidates else 0
            values.extend((candidates[0], str(rank or "—")))
            hits[name+"首选"] += int(rank == 1)
            hits[name+"前三"] += int(rank > 0)
        print("\t".join(values))
    print("合计", len(rows), dict(hits))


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


def trace_payload(paced):
    # Keep complete full/half pairs, one in four, for the slower paced replay.
    return "".join(r for i, r in enumerate(trace_input()) if not paced or i//2 % 4 == 0)


def stages(program, resources, paced):
    """Compare component means on the same slow events, without adding separate P95s."""
    import numpy as np

    payload = trace_payload(paced)
    flags = ["--stages", "--paced"] if paced else ["--stages"]
    columns = "total encoder history joint hints other history_batches older_only_batches".split()
    for root in resources:
        output = subprocess.check_output([program, root, *flags], input=payload, text=True)
        events = np.loadtxt(output.splitlines())
        for name, part in (("1-14", events[events[:, 0] <= 14]), ("15+", events[events[:, 0] > 14])):
            # Rank by total time, then look at what ran inside exactly those keypresses.
            slow = part[np.argsort(part[:, 1])[len(part)*95//100:]]
            for label, rows in (("all", part), ("slowest 5%", slow)):
                means = rows[:, 1:].mean(axis=0).round(3).tolist()
                print(root, name, label, len(rows), dict(zip(columns, means, strict=True)), flush=True)


def compare_traces(resources, programs, paced=False, trial=None):
    """Time two builds or two models on identical events, in opposite orders."""
    import numpy as np

    payload = trace_payload(paced)
    flags = ["--trace", "--paced"] if paced else ["--trace"]
    print("sequences", payload.count("\n"), "gap ms", 50 if paced else 0, flush=True)
    count = sum(len(r.split("\t")[1]) for r in payload.splitlines())
    roots = (resources, trial or resources)
    labels = roots if trial else programs
    expected = {}
    timings = collections.defaultdict(list)
    for i in (0, 1, 1, 0):
        proc = subprocess.run([programs[i], roots[i], *flags], input=payload,
                              stdout=subprocess.PIPE, text=True, check=True)
        rows = []
        for line in proc.stdout.splitlines():
            size, elapsed, choices = line.split("\t")
            rows.append((size, choices))
            timings[i, "1-14" if int(size) <= 14 else "15+"].append(float(elapsed))
        if len(rows) != count:
            raise ValueError(f"expected {count} frames, got {len(rows)}")
        reference = expected.setdefault(i if trial else 0, rows)
        changed = sum(a != b for a, b in zip(expected[0], rows, strict=True))
        print(labels[i], "events", count, "changed rows", changed, flush=True)
        if rows != reference:
            raise ValueError("candidate rows differ for the same model")
    for (i, length), values in sorted(timings.items()):
        print(labels[i], length, len(values), "P50/P95 ms", np.percentile(values, [50, 95]).round(3))


@contextmanager
def temporary_config(resources, config, *, public=True):
    """Replay identical native weights with different lookup metadata."""
    base = Path(resources).resolve()
    with TemporaryDirectory() as folder:
        dest = Path(folder)
        for path in (*base.glob("*.bin"), base/"readings.json"):
            (dest/path.name).symlink_to(path)
        if public:
            (dest/"public.tsv").symlink_to(base/"public.tsv")
        else:
            (dest/"public.tsv").touch()
        (dest/"joint.json").write_text(json.dumps(config, ensure_ascii=False))
        yield dest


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
    with temporary_config(base, config) as dest:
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


def memory(exe, root):
    from training.eval.lex_metrics import PROBE, at_offset

    rows = [json.loads(line) for line in PROBE.open()]
    new = [(r[5], r[4]) for r in rows if r[0] == "han"]
    cases, queries = [], []
    for group, left, raw, gold, word, code, start in rows:
        if group == "conflict":
            (code, word), = [(k, t) for k, t in new if k in raw]
        elif group != "han":
            continue
        cases.append((group, gold, word, start, raw))
        queries.append(f"{code}\t{word}\t{left}\t{raw}\n")
    proc = subprocess.run([exe, root, "--memory"], input="".join(queries),
                          text=True, stdout=subprocess.PIPE, check=True)
    output = list(map(json.loads, proc.stdout.splitlines()))
    counts = collections.defaultdict(collections.Counter)
    for (group, gold, word, start, raw), result in zip(cases, output, strict=True):
        for stage, choices in result.items():
            m = counts[group, stage]
            m["n"] += 1
            m["sentence"] += choices[0] == gold
            m["sentence3"] += gold in choices[:3]
            if group == "han":
                present = [at_offset(item, word, start) for item in choices]
                m["term"] += present[0]
                m["term3"] += any(present[:3])
                m["term4"] += any(present)
    for k, stats in sorted(counts.items()):
        print(*k, dict(stats), flush=True)
    return output


def usage_sample(independent):
    groups = collections.defaultdict(list)
    for r in map(json.loads, (ROOT/"private/benchmark-v1/joint-dev.jsonl").open()):
        groups[r["group"], len(r["keys"]) % 2].append((r["left"], r["keys"], *r["targets"]))
    rng, extra = random.Random(206), random.Random(207)
    selected = []
    for key, group in sorted(groups.items()):
        rows = rng.sample(group, min(120, len(group)))
        if independent:
            used = {r[1] for r in rows}
            rows = extra.sample([r for r in group if r[1] not in used], 320)
        selected.extend((key, r) for r in rows)
    return selected


def usage(resources, selected, effort):
    """Replay every key with empty local memory, keeping the order for paired comparisons."""
    def replay_chunk(chunk):
        query = "".join("\t".join(item)+"\n" for _, item in chunk)
        proc = subprocess.run([effort, resources, "--trajectory"], input=query,
                              stdout=subprocess.PIPE, text=True, check=True)
        return [(key, list(map(int, row.split())))
                for (key, _), row in zip(chunk, proc.stdout.splitlines(), strict=True)]

    stats = collections.defaultdict(collections.Counter)
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        chunks = (selected[i:i+40] for i in range(0, len(selected), 40))
        for part in pool.map(replay_chunk, chunks):
            results.extend(part)
            for key, (_, _, first, picks, tabs, ok, regressions, gap, late) in part:
                stats[key].update(n=1, first=first, picks=picks, tabs=tabs, ok=ok,
                                  prefix_lost=int(regressions > 0), regressions=regressions,
                                  unrecovered=int(gap > 0), lost_chars=gap, first_loss_at_stop=late,
                                  extra=picks+tabs-1 if ok else 0)
    total = collections.Counter()
    for key, counts in sorted(stats.items()):
        total.update(counts)
        print(key, dict(counts), flush=True)
    print("全部", dict(total), flush=True)
    return results


def compare_prefixes(resources, selected, effort):
    """Change only the displayed prefix. Leave the actual resource folder untouched."""
    config = json.loads((Path(resources)/"joint.json").read_text())
    runs = []
    for method in ("agreement", "path"):
        print(method, flush=True)
        with temporary_config(resources, dict(config, pathPrefix=method == "path")) as root:
            runs.append(usage(root, selected, effort))

    paired = collections.defaultdict(collections.Counter)
    for (key, a), (_, b) in zip(*runs, strict=True):
        if a[2] != b[2]:
            raise ValueError("prefix display changed the first choice")
        if not (a[5] and b[5]):
            paired[key].update(incomplete=1)
            continue
        change = (b[3]+b[4]) - (a[3]+a[4])
        paired[key].update(saved=int(change < 0), equal=int(change == 0), more=int(change > 0),
                           extra_delta=change, first_missed=int(not a[2]),
                           missed_delta=change if not a[2] else 0)
    for key, counts in sorted(paired.items()):
        print("paired", key, dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("resources", nargs="+")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fixed", action="store_true", help="compare full and displayed choices in docs/TASKS.md")
    mode.add_argument("--usage", action="store_true", help="python -m debug.bench --usage (needs build/Effort)")
    mode.add_argument("--compare-prefixes", action="store_true",
                      help="same model, compare final-path agreement with expected savings")
    parser.add_argument("--independent", action="store_true", help="second usage sample, 1,920 inputs")
    parser.add_argument("--effort", type=Path, default=ROOT/"build/Effort", help="Effort executable for --usage")
    mode.add_argument("--dev", action="store_true", help="6,000 paired full and half inputs from joint-dev")
    mode.add_argument("--trace", type=Path, nargs=2, metavar=("BASE", "TRIAL"),
                      help="compare two Profile binaries on every keystroke")
    mode.add_argument("--trace-models", type=Path, metavar="PROFILE",
                      help="compare two resource folders with the same Profile binary")
    mode.add_argument("--stages", type=Path, metavar="STAGES",
                      help="component means in all and the slowest 5%% of keystrokes")
    parser.add_argument("--paced", action="store_true",
                        help="trace one in four pairs and pause 50 ms between keys")
    mode.add_argument("--mixed", action="store_true", help="lowercase ASCII keys, at most 48")
    mode.add_argument("--english-dict", type=Path, help="compare independent English hints on mixed-dev")
    mode.add_argument("--identifiers", action="store_true", help="same model, without and with English parts")
    mode.add_argument("--rows", type=Path, help="JSONL with group, left, keys and targets")
    args = parser.parse_args()
    if args.paced and not (args.trace or args.trace_models or args.stages):
        parser.error("--paced requires --trace, --trace-models or --stages")
    if args.stages:
        stages(args.stages, args.resources, args.paced)
        raise SystemExit
    if args.fixed:
        for root in args.resources:
            print(root)
            fixed(root)
        raise SystemExit
    if args.trace_models:
        if len(args.resources) != 2:
            parser.error("--trace-models needs two resource folders")
        compare_traces(args.resources[0], [args.trace_models]*2, args.paced, args.resources[1])
        raise SystemExit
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
    if args.usage or args.compare_prefixes:
        selected = usage_sample(args.independent)
        for root in args.resources:
            print(root)
            if args.compare_prefixes:
                compare_prefixes(root, selected, args.effort)
            else:
                memory(ROOT/"build/CursorCheck", root)
                usage(root, selected, args.effort)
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
