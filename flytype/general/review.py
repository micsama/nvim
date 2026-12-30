"""Local IME replay. Raw feedback and all derived cases stay outside Git."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
from general.eval import Predictor, direct, ROOT

LOG = Path(os.getenv("FLY_FEEDBACK", Path.home() / "Library/Application Support/FlypyLab/Feedback")) / "ime.jsonl"
OUT = ROOT / "private/review"


def read(path):
    if path.exists():
        with path.open() as f:
            for line in f:
                if line.endswith("\n") and line.strip():
                    yield json.loads(line)


def save(name, rows):
    path = OUT / name
    temp = path.with_suffix(".tmp")
    with temp.open("w") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=f)
    temp.replace(path)


def collect(events):
    prior = None
    common = None
    models = {}
    decoders = {}
    erased = {e["id"] for e in events if e["action"] == "backspace"}
    for e in events:
        picks = e.get("picks")
        if not picks:
            continue
        left = picks[0]["left"]
        keys = "".join(p["keys"] for p in picks)
        text = "".join(p["text"] for p in picks)
        if len(text) != (len(keys)+1)//2 or len(text) > 24:
            continue
        pool = [s for s in picks[0]["top"] if len(s) == len(text)]
        name = e["model"]
        variant = name.removesuffix("-phrases")
        use_words = variant.endswith("-common")
        stem = variant.removesuffix("-common")
        decoder = None
        if stem.startswith("lattice-modern"):
            base, decoder = stem.replace("lattice-", "cursor-"), "half"
        elif stem in ("lattice-scale", "lattice-library"):
            base, decoder = stem.replace("lattice-", "cursor-"), "prefix"
        elif stem in ("lattice-gated", "lattice-half", "lattice-prefix", "lattice"):
            base = "cursor-balanced"
            decoder = "half" if stem == "lattice" else stem.removeprefix("lattice-")
        else:
            base = name
        if base not in models:
            models[base] = Predictor(base if base == "cursor-v2" else ROOT/"private"/base)
        model = models[base]
        scores, states = model.features(keys, left)
        if decoder in ("half", "prefix"):
            from general.lattice import blend_context
            scores, states = blend_context(model, keys, left, scores, states)
        raw = direct(scores, 9)
        if decoder and len(scores) > 1:
            from general.joint_eval import load_decoder
            from general.lattice import ranked
            if decoder not in decoders:
                _, decoders[decoder] = load_decoder(decoder, ROOT/"private/cursor-balanced")
            nodes = [(c, v, model.code[keys[2*i:2*i+2]][2].start)
                     for i, (c, v) in enumerate(scores)]
            terms = ()
            if name.endswith("-phrases"):
                from general.phrase_counts import bonuses, load
                if prior is None:
                    prior = load()
                terms = bonuses(prior, keys)
            if use_words and common is None:
                from general.common_words import PATH
                common = set(PATH.read_text().splitlines())
            raw = ranked(nodes, decoders[decoder], states, 9, phrases=terms,
                         words=common if use_words else None,
                         contextual=left[-1:] in model.context)
        shown = pool[0] if pool else None
        pool.extend(raw)
        yield dict(id=e["id"], left=left, keys=keys, committed=text,
                   model=e["model"], shown=shown, raw=raw,
                   edited=e["id"] in erased,
                   manual=(e["signal"] in ("explicit", "segmented") if "signal" in e
                           else len(picks)>1 or picks[0]["rank"]>1),
                   choices=list(dict.fromkeys([text]+pool)))


def contextualize(events, rows):
    """Attach observed continuation for offline inspection only."""
    active = {r["id"]: r for r in rows if not r["edited"]}
    following = None
    for event in reversed(events):
        row = active.get(event["id"])
        if not row:
            following = None
            continue
        time = datetime.fromisoformat(event["time"])
        row["right"] = ""
        if following:
            then, nxt = following
            expected = (row["left"] + row["committed"])[-8:]
            if nxt["left"] == expected and 0 <= (then-time).total_seconds() <= 15:
                row["right"] = (nxt["committed"] + nxt["right"])[:16]
        following = time, row


def review(limit, size):
    events = list(read(LOG))
    rows = list(collect(events))
    contextualize(events, rows)
    if limit:
        rows = rows[-limit:]
    save("outputs.jsonl", rows)
    blind = [dict(id=r["id"],left=r["left"],text=r["raw"][0]) for r in rows if r["raw"]]
    save("blind.jsonl", blind)
    save("inputs.jsonl", (dict(left=r["left"], text=s) for r in rows for s in r["choices"]))
    cache = OUT / "scores.jsonl"
    subprocess.run([ROOT / "private/scorer/bin/python", ROOT / "general/score.py",
                    OUT / "inputs.jsonl", "-o", cache, "--size", size], check=True)
    scores = {(s["left"],s["text"]): s["nll"] for s in read(cache)}
    queue, manual, ranked = [], [], []
    for r in rows:
        costs = {t:scores[r["left"],t] for t in r["choices"] if (r["left"],t) in scores}
        if r["committed"] not in costs:
            continue
        best = min(costs, key=costs.get)
        raw = [t for t in r["raw"] if t in costs]
        if raw:
            pick = min(raw, key=costs.get)
            ranked.append(dict(**r, suggestion=pick, gap=round(costs[raw[0]]-costs[pick],3)))
        delta = round(costs[r["committed"]]-costs[best], 3)
        if r["manual"] and not r["edited"]:
            manual.append(dict(id=r["id"], left=r["left"], keys=r["keys"], target=r["committed"]))
        if r["manual"] or r["edited"] or delta >= 3:
            queue.append(dict(**r, suggestion=best, gap=delta))
    save("suggestions.jsonl", sorted(queue, key=lambda r:-r["gap"]))
    save("manual.jsonl", manual)
    save("ranked.jsonl", ranked)
    for manual_pick in (False, True):
        group = [r for r in ranked if r["manual"] == manual_pick and not r["edited"]]
        print("manual" if manual_pick else "default",len(group),
              "disagree>=3",sum(r["gap"]>=3 for r in group),
              "match committed",sum(r["suggestion"]==r["committed"] for r in group),
              "in pool",sum(r["committed"] in r["raw"] for r in group))
    print("replayed", len(rows), "queued", len(queue), "manual", len(manual),
          "strong disagreements", sum(r["gap"]>=3 for r in queue))


def audit():
    answers = {r["id"]: r for r in read(OUT / "blind-answers.jsonl")}
    groups = {"default": [], "manual": []}
    for row in read(OUT / "ranked.jsonl"):
        reply = answers.get(row["id"])
        if row["edited"] or not reply or reply["text"] != row["raw"][0]:
            continue
        group = "manual" if row["manual"] else "default"
        groups[group].append(dict(**row, answer=reply["answer"]))
    for group, rows in groups.items():
        changed = [r for r in rows if r["answer"] != r["raw"][0]]
        print(group, len(rows), "changed", len(changed),
              "length mismatch", sum(len(r["answer"]) != len(r["raw"][0]) for r in changed),
              "alternate in pool", sum(r["answer"] in r["raw"] for r in changed),
              "ranking gap >=3", sum(r["gap"] >= 3 for r in rows))
        if group == "manual":
            for key in ("answer", "suggestion"):
                print(key, "matches selection", sum(r[key] == r["committed"] for r in rows))
    save("audit.jsonl", groups["default"] + groups["manual"])


def confirm(event_id, target):
    row = next((r for r in read(OUT / "suggestions.jsonl") if r["id"] == event_id), None)
    if not row:
        raise SystemExit("未找到该记录")
    if not target:
        target = row["suggestion"]
    if len(target) != len(row["committed"]):
        raise SystemExit("目标字数与键串不匹配")
    saved = {r["id"]: r for r in read(OUT / "confirmed.jsonl")}
    saved[event_id] = dict(id=event_id, left=row["left"], keys=row["keys"], target=target)
    save("confirmed.jsonl", saved.values())
    print("confirmed", len(saved))


def replay(checkpoint):
    model = Predictor(checkpoint)
    for name in ("manual", "confirmed"):
        cases = {(r["left"],r["keys"]):r["target"] for r in read(OUT / (name+".jsonl"))}
        ranks = []
        for (left,keys), target in cases.items():
            pool = direct(model.scores(keys,left))
            ranks.append(pool.index(target)+1 if target in pool else 10)
        print(name, len(ranks), "top1/3/9", [sum(r<=k for r in ranks) for k in (1,3,9)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", choices=("2b", "4b"), default="4b")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--replay", metavar="CHECKPOINT")
    parser.add_argument("--confirm", metavar="EVENT_ID")
    parser.add_argument("--target")
    args = parser.parse_args()
    if args.size == "4b":
        OUT = OUT / "4b"
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    if args.audit:
        audit()
    elif args.confirm:
        confirm(args.confirm, args.target)
    elif args.replay:
        replay(args.replay)
    else:
        review(args.limit, args.size)
