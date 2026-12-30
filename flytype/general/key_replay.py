"""Mac-only evaluation. Derived queries stay below private/key-actions/."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
import re

import subprocess
import torch
from general.key_lexicon import Hints

from general.key_model import make_model, RUNS, OUT
from general.review import LOG, read
from general.typing_test import samples, BUILD

LOCAL = OUT / "choices.jsonl"
RES = OUT.parents[1] / "build/FlyCursor.app/Contents/Resources"


def freeze():
    os.umask(0o077)
    # samples() traverses the log twice, first to remove later deletions.
    with LOCAL.open("x") as out:
        for r in read(OUT.parent / "typing-test/badcases.jsonl"):
            if r.get("target") and not r.get("wrongKeys"):
                print(json.dumps(["notes", r["left"], r["keys"], r["target"]]), file=out)
        for r in samples(list(read(LOG))):
            if r["keys"] != r["query"]:
                continue
            if r["signal"] in ("explicit", "segmented"):
                group = "selected"
            elif r["signal"] in ("legacy-segmented", "alternate"):
                group = "legacy"
            else:
                continue
            print(json.dumps([group, r["left"], r["keys"], r["committed"]]), file=out)


def probe(limit):
    groups = defaultdict(list)
    for item in read(OUT.parent / "mixed-v1/dev.jsonl"):
        mode = "half" if item["mask"].count("Z") % 2 else "full"
        groups[item["group"]+"-"+mode].append(item)
    for name, rows in sorted(groups.items()):
        rows.sort(key=lambda r: sha256((r["raw"]+r["mask"]).encode()).digest())
        for r in rows[:limit]:
            yield name, "", r["raw"].lower(), {x.lower() for x in r["targets"]}, r["mask"]


def mask(text, ends):
    return "".join(("E" if c.isascii() else "Z")*(b-a)
                   for a, b, c in zip((0,)+ends, ends, text))


def report(label, rows, predictions):
    by_group = defaultdict(Counter)
    for (name, _, _, gold, boundary), candidates in zip(rows, predictions, strict=True):
        count = by_group[name]
        count["n"] += 1
        count["first"] += bool(candidates and candidates[0] in gold)
        count["three"] += bool(gold.intersection(candidates[:3]))
        if boundary:
            count["boundary"] += bool(candidates and re.fullmatch(
                "".join("[a-zA-Z0-9]" if c == "E" else "[^a-zA-Z0-9]"
                        for c in re.sub("ZZ", "Z", boundary)), candidates[0]))
    print(label, json.dumps(by_group, sort_keys=True), flush=True)


@torch.no_grad()
def path_scores(model, left, raw, texts):
    # Teacher-force each spelling using only its own prefix, even if pruned in search.
    ids = torch.tensor([model.abc.input(left, raw)])
    enc = model.encode(ids)
    steps = torch.tensor([model.abc.align(left, raw, t) for t in texts])
    pos, prev, codes, slots = steps.unbind(-1)
    hints = None
    if model.evidence is not None:
        following = model.evidence.following(ids)[0, pos]
        hits = torch.tensor(model.evidence.lex.english(raw))
        hints = (following, hits[pos-len(ids[0])+len(raw)])
    logits, _ = model.decode(enc[0, pos], prev, codes, hints=hints)
    lp = logits.log_softmax(-1).gather(-1, slots.unsqueeze(-1))
    return lp.sum((1,2)).tolist()


def native(requests, model):
    payload = "".join(left + "\t" + keys + "\n" for left, keys in requests)
    result = subprocess.run([BUILD / "CursorCheck", RES, "--scores"], text=True,
                            input=payload, capture_output=True, check=True)
    for query, line in zip(requests, result.stdout.splitlines(), strict=True):
        entries = [item for item in json.loads(line)
                   if len(item["text"]) == (len(query[1])+1)//2 and
                   "boundary" not in item["score"]]
        entries = entries[:8]
        if len(entries) > 1:
            values = path_scores(model, *query, [e["text"] for e in entries])
            # Two models supply log scores. Both see the same consumed keys.
            for e, v in zip(entries, values):
                e["combined"] = e["score"]["final"] + .5*v
            entries.sort(key=lambda e: -e["combined"])
        requests[query] = [item["text"] for item in entries[:3]]


def segments(raw, tags, left):
    return [raw[m.start():m.end()] if m[0][0] == "E" else
            (left if not m.start() else "", raw[m.start():m.end()])
            for m in re.finditer("Z+|E+", tags)]


def combine(model, hints, queries):
    requests = {}
    jobs = []
    for left, raw in queries:
        paths = model.search(left, raw)
        best = paths[0]
        tags = mask(best.text, best.ends)
        parts = segments(raw, tags, left)
        for part in parts:
            if isinstance(part, tuple):
                requests[part] = None
        whole = (left, raw)
        if all(model.abc.code(raw, pos) for pos in range(0, len(raw), 2)):
            requests[whole] = None
        jobs.append((whole, paths, parts))
    native(requests, model)
    results = []
    for whole, paths, parts in jobs:
        left, raw = whole
        chinese = requests.get(whole, [])
        options = [""]
        for part in parts:
            choices = [hints.spelling(part)] if isinstance(part, str) else requests[part]
            options = [p+s for p in options for s in choices][:3]
        # A full English word can re-enter even if its copy path was pruned.
        literal = hints.spelling(raw)
        known = raw.lower() in hints.words
        # Nearby Latin text is a weak cue, not evidence about every topic.
        latin = re.search("[a-zA-Z]{2,}", left[-12:])
        if chinese and known:
            english_first = latin or (parts == [raw] and paths[0].score > -0.7)
            pair = [literal, chinese[0]] if english_first else [chinese[0], literal]
            options = pair + options + chinese
        elif known and not chinese:
            options = [literal] + options
        elif chinese and len(parts) == 1 and isinstance(parts[0], tuple):
            options = chinese
        options += [p.text for p in paths] + chinese + [raw]
        # Preserve the preferred spelling without filling the row with case variants.
        seen = set()
        distinct = []
        for text in options:
            if text.lower() not in seen:
                seen.add(text.lower())
                distinct.append(text)
        results.append(distinct)
    return results


def replay(run, rows):
    model = make_model(run).eval()
    hints = model.evidence.lex if model.evidence is not None else Hints()
    predictions = combine(model, hints, [(l, k) for _, l, k, _, _ in rows])
    report(run+"+native+words", rows, [[s.lower() for s in pool] for pool in predictions])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--query", nargs="+")
    p.add_argument("--trial", action="store_true")
    p.add_argument("--left", default="")
    p.add_argument("--local", action="store_true")
    p.add_argument("--limit", type=int, default=200)
    p.add_argument("runs", nargs="+", choices=RUNS)
    args = p.parse_args()
    torch.set_num_threads(1)
    if args.trial:
        model = make_model(args.runs[0]).eval()
        hints = model.evidence.lex if model.evidence is not None else Hints()
        print("小鹤 · 乙方案试打    输入按键或「前文|按键」，回车看候选。空行退出。")
        while True:
            try:
                line = input("› ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line:
                break
            left, _, raw = line.rpartition("|")
            if not re.fullmatch("[A-Za-z0-9]{1,64}", raw) or "\t" in left:
                print("请输入 1–64 个英文字母或数字。")
                continue
            result, = combine(model, hints, [(left, raw)])
            print("   ".join(f"{i} {t}" for i, t in enumerate(result[:5], 1)))
        raise SystemExit()
    if args.query:
        model = make_model(args.runs[0]).eval()
        for raw, result in zip(args.query, combine(model, Hints(), [(args.left, k) for k in args.query])):
            print(raw, result[:5])
        raise SystemExit()
    if args.local:
        from general.scale_eval import decode
        if not LOCAL.exists():
            freeze()
        rows = [(g, l, k, {t}, "") for g, l, k, t in read(LOCAL)]
        report("native", rows, decode(RES, [(l, k) for _, l, k, _, _ in rows]))
    else:
        rows = list(probe(args.limit))
    for run in args.runs:
        replay(run, rows)
