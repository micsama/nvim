"""Paired W2 diagnostics. Use the fixed test split only after choosing a model."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import cache
import json
from pathlib import Path
import random
import subprocess

from debug.bench import ROOT, development, memory, mixed_cases, temporary_config, usage_sample
from debug.context_pairs import pairs
from training.eval.lex_metrics import at_offset

DATA = ROOT / "private"
BASE = DATA / "key-actions/runs/w2"
LAB = DATA / "w2-lab"
JOINT = DATA / "benchmark-v1/joint-dev.jsonl"


def screen(split="screen"):
    if split == "switching":
        for row in mixed_cases():
            if row["group"] in ("mixed", "english"):
                yield row["group"], row["left"], row["keys"], row["targets"]
        return
    if split == "documents":
        from training.corpus.mixed_windows import DEST

        for name in ("transfer", "dev"):
            group = "cross-project" if name == "transfer" else "engineering"
            for r in map(json.loads, (DEST / f"{name}.jsonl").open()):
                yield group, r["left"], r["keys"], [r["target"]]
        return
    if split != "screen":
        for r in map(json.loads, JOINT.with_name(f"joint-{split}.jsonl").open()):
            yield r["group"], r["left"], r["keys"], r["targets"]
        return
    for keys, pair in pairs(JOINT):
        for left, targets in pair:
            yield ("pair-half" if len(keys) % 2 else "pair-full", left, keys, sorted(targets))
    for r in development():
        yield (r["group"], r["left"], r["keys"], r["targets"])
    rng = random.Random(206)
    for name, path, n in [
        ("daily", DATA / "everyday/daily.jsonl", 1200),
        ("word-probe", BASE / "words.jsonl", 2000),
    ]:
        rows = [json.loads(line) for line in path.open()]
        for r in rng.sample(rows, n):
            yield (name, r["left"], r["keys"], r["targets"])
    mixed = defaultdict(list)
    for r in mixed_cases():
        mixed[r["group"]].append(r)
    for group, n in (("mixed", 1200), ("english", 538)):
        for r in rng.sample(mixed[group], n):
            yield (group, r["left"], r["keys"], r["targets"])


def query(exe, root, args, lines):
    size = 40 if "--predict" in args else 800
    if len(lines) > size:
        rows = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            chunks = (lines[i : i + size] for i in range(0, len(lines), size))
            for part in pool.map(lambda chunk: query(exe, root, args, chunk), chunks):
                rows.extend(part)
                if len(lines) > 10000 and (len(rows) % 6400 == 0 or len(rows) == len(lines)):
                    print("replayed", len(rows), "/", len(lines), flush=True)
        return rows
    out = subprocess.run(
        [exe, root, *args], input="".join(lines), text=True, check=True, stdout=subprocess.PIPE
    )
    rows = list(map(json.loads, out.stdout.splitlines()))
    assert len(rows) == len(lines)
    return rows


def displayed(exe, root):
    """Compare complete sentences with the first three visible cells on the usage sample."""
    rows = usage_sample(independent=False)
    lines = [f"{left}\t{keys}\n" for _, (left, keys, *_) in rows]
    complete = query(exe, root, ["--decode"], lines)
    visible = query(exe, root, ["--predict"], lines)
    counts = defaultdict(Counter)
    for (group, (_, _, *answers)), full, shown in zip(rows, complete, visible, strict=True):
        rank = next((i for i, item in enumerate(full, 1) if item in answers), None)
        hit = any(item in answers for item in shown)
        counts[group].update(
            n=1,
            first=int(shown[0] in answers),
            full3=int(rank is not None),
            shown3=int(hit),
            third=int(rank == 3),
            hidden_third=int(rank == 3 and not hit),
            gained=int(hit and not rank),
            lost=int(rank is not None and not hit),
        )
    for group, stats in sorted(counts.items()):
        print(group, dict(stats))
    print("total", dict(sum(counts.values(), Counter())))


def memory_pairs():
    """Match two genuine two-character words at the same keys in different sentences."""
    from training.corpus.key_switch_data import DATA as corpus, word_breaker

    segment = word_breaker(corpus / "sources/jieba/jieba-dict.txt")
    groups = defaultdict(lambda: defaultdict(list))
    for r in map(json.loads, JOINT.open()):
        keys = r["keys"]
        if len(r["targets"]) != 1 or len(keys) % 2 or len(keys) < 6:
            continue
        (text,) = r["targets"]
        if len(keys) != len(text) * 2:
            continue
        bounds = segment(text)
        for a, b in zip(bounds, bounds[1:]):
            if b - a != 2:
                continue
            raw = keys[2 * a : 2 * b]
            groups[raw][text[a:b]].append((r["left"], keys, text, 2 * a))
    rng = random.Random(206)
    for raw, words in sorted(groups.items()):
        if len(words) < 2:
            continue
        a, b = rng.sample(sorted(words), 2)
        probes = [rng.choice(words[t]) for t in (a, b)]
        if any(keys.count(raw) != 1 for _, keys, _, _ in probes):
            continue
        for (correct, other), row in zip(((a, b), (b, a)), probes):
            left, keys, text, start = row
            for kind, learned in (("same", correct), ("other", other)):
                yield kind, raw, learned, left, keys, text, start, correct


def interference(exe, root, name):
    rows = list(memory_pairs())
    lines = [f"{code}\t{term}\t{left}\t{raw}\n" for _, code, term, left, raw, *_ in rows]
    output = query(exe, root, ["--memory"], lines)
    counts = defaultdict(Counter)
    for (kind, _, _, _, _, target, start, word), result in zip(rows, output, strict=True):
        blank = at_offset(result["base"][0], word, start)
        for stage, choices in result.items():
            first = at_offset(choices[0], word, start)
            counts[kind, stage].update(
                n=1,
                term=int(first),
                sentence=int(choices[0] == target),
                gain=int(first and not blank),
                lost=int(blank and not first),
            )
    for key, value in sorted(counts.items()):
        print(*key, dict(value), flush=True)
    (LAB / f"{name}-paired.json").write_text(json.dumps(output, ensure_ascii=False))


def survival(exe, root):
    """Identify the first lost expansion independently of the displayed rank."""
    rows = [r for r in screen() if r[0] in ("pair-half", "pair-full", "word-probe")]
    lines = [f"{left}\t{raw}\n" for _, left, raw, _ in rows]
    results = query(exe, root, ["--paths"], lines)
    stats = defaultdict(Counter)
    for (group, _, raw, targets), result in zip(rows, results, strict=True):
        finals = result["finals"]
        stat = stats[group]
        stat["n"] += 1
        rank = next((i for i, t in enumerate(finals) if t in targets), None)
        if rank is not None:
            stat["won" if rank == 0 else "2-3" if rank < 3 else "4"] += 1
            continue
        reasons = []
        for target in targets:
            assert (len(raw) + 1) // 2 == len(target)
            for step, char in enumerate(target):
                branch = result["branches"].get(target[:step])
                if branch is None:
                    reasons.append((step, "beam"))
                    break
                if char not in branch:
                    reasons.append((step, "action"))
                    break
            else:
                reasons.append((len(target), "beam"))
        step, why = max(reasons)
        step -= why == "beam"
        position = "first" if step == 0 else "last" if step == len(targets[0]) - 1 else "middle"
        stat[f"{position}-{why}"] += 1
    for group, stat in sorted(stats.items()):
        print(group, dict(stat), flush=True)


@cache
def public_terms():
    from training.model.joint_lexicon import Lexicon
    from training.model.key_actions import Alphabet, OUT

    return Lexicon(Alphabet(json.loads((OUT / "table.json").read_text()))).groups


def lexical_group(group, left, key, targets):
    """A whole-code match. Even the no-match group may contain shorter hits."""
    from training.model.key_actions import han_keys

    if group != "word" or not left or not 3 <= len(key) <= 8:
        return None
    words = {word for word, _ in public_terms().get(han_keys(key), ())}
    if not words:
        return "no-term"
    return "listed" if words.intersection(targets) else "conflicting"


def compare_public(exe, root):
    """Measure inference-time public lookup, including shorter spans, on identical weights."""
    rows = [r for r in screen("dev") if lexical_group(*r) in ("listed", "conflicting")]
    rows.extend(r for r in screen() if r[0] == "word-probe" or lexical_group(*r) == "no-term")
    lines = [left + "\t" + keys + "\n" for _, left, keys, _ in rows]
    config = json.loads((root / "joint.json").read_text())
    with temporary_config(root, config, public=False) as empty:
        bare = query(exe, empty, ["--decode"], lines)
    normal = query(exe, root, ["--decode"], lines)
    metrics(rows, bare, normal)


def metrics(rows, old, new):
    stats = defaultdict(Counter)
    paired = {}
    for row, before, after in zip(rows, old, new, strict=True):
        group, left, key, targets = row
        a, b = before[0] in targets, after[0] in targets
        u, v = (bool(set(targets).intersection(seq[:3])) for seq in (before, after))
        if group.startswith("pair-"):
            if key in paired:
                x, y = paired.pop(key)
                stats[group]["both"] += y and b
                stats[group]["old_both"] += x and a
            else:
                paired[key] = a, b
        buckets = [group]
        if group in ("tech", "word", "long"):
            buckets.extend(
                ("joint", "half" if len(key) % 2 else "full", "with-left" if left else "empty-left")
            )
            kind = lexical_group(*row)
            if kind:
                buckets.append(kind)
        if group == "word-probe":
            buckets.append("two-char" if len(key) == 4 else "longer-term")
        for bucket in buckets:
            stats[bucket].update(
                n=1,
                first=int(b),
                top3=int(v),
                gain=int(b and not a),
                lost=int(a and not b),
                net=int(b) - int(a),
                net3=int(v) - int(u),
                changed=int(before[0] != after[0]),
            )
    for group, counts in sorted(stats.items()):
        print(group, dict(counts), flush=True)
    return stats


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("name")
    cli.add_argument("resources", nargs="?", type=Path, default=BASE / "Resources")
    cli.add_argument("--exe", type=Path, default=ROOT / "build/CursorCheck")
    cli.add_argument("--reference", default="base")
    cli.add_argument(
        "--only", nargs="+", help="screen groups, memory, paired, paths, public, display or lexical"
    )
    cli.add_argument(
        "--split", choices=["screen", "dev", "test", "documents", "switching"], default="screen"
    )
    args = cli.parse_args()
    if args.split == "test" and args.only:
        cli.error("run the fixed test as a whole")
    LAB.mkdir(exist_ok=True)
    if args.only == ["display"]:
        displayed(args.exe, args.resources)
        raise SystemExit
    if args.only == ["public"]:
        compare_public(args.exe, args.resources)
        raise SystemExit
    if args.only == ["paths"]:
        survival(args.exe, args.resources)
        raise SystemExit
    if args.only == ["paired"]:
        interference(args.exe, args.resources, args.name)
        raise SystemExit
    if args.split == "screen" and (not args.only or "memory" in args.only):
        mem = memory(args.exe, args.resources)
        (LAB / f"{args.name}-memory.json").write_text(json.dumps(mem, ensure_ascii=False))
    if args.only == ["memory"]:
        raise SystemExit
    rows = list(screen(args.split))
    suffix = "" if args.split == "screen" else f"-{args.split}"
    idx = [i for i, r in enumerate(rows) if not args.only or r[0] in args.only]
    if args.only == ["lexical"]:
        idx = [i for i, row in enumerate(rows) if lexical_group(*row) in ("listed", "conflicting")]
    if not idx:
        cli.error("no matching examples")
    samples = [rows[i] for i in idx]
    result = query(
        args.exe, args.resources, ["--decode"], [left + "\t" + keys + "\n" for _, left, keys, _ in samples]
    )
    old = result
    if args.name != args.reference:
        ref = json.loads((LAB / f"{args.reference}{suffix}.json").read_text())
        old = [ref[i] for i in idx]
    metrics(samples, old, result)
    if not args.only:
        (LAB / f"{args.name}{suffix}.json").write_text(json.dumps(result, ensure_ascii=False))
