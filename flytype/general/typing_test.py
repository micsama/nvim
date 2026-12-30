"""Replay observed IME queries locally. Only reviewed targets count as answers."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess

from general.dataset import ROOT
from general.review import LOG, read


OUT = ROOT / "private/typing-test"
BUILD = ROOT / "build"


def samples(events):
    erased = {e["id"] for e in events if e["action"] == "backspace"}
    seen = set()
    for event in events:
        picks = event.get("picks")
        uid = event["id"]
        if not picks or uid in seen:
            continue
        seen.add(uid)
        # Old releases recorded only the consumed keys for each segment.
        first = picks[0]
        keys = "".join(p["keys"] for p in picks)
        query = first.get("query") or keys
        if not re.fullmatch("[a-z]{1,48}", keys) or not first["top"]:
            continue
        if uid in erased:
            signal = "deleted"
        elif event.get("signal"):
            signal = event["signal"]
        elif len(picks) > 1:
            signal = "legacy-segmented"
        elif first["rank"] > 1:
            signal = "alternate"
        elif event["action"] == "space":
            signal = "space"
        else:
            signal = "other"
        # A prefix followed by another explicit pick has signal "segmented".
        # Count it once per composition, even if several prefixes were offered.
        offered = any(c["score"].get("boundary") for p in picks for c in p.get("scores") or [])
        picked = any((p.get("selectedScore") or {}).get("boundary") for p in picks)
        yield dict(id=uid, time=event.get("time"), model=event["model"], version=event.get("version"),
                   prefixOffered=offered, prefixPicked=picked, pickCount=len(picks),
                   left=first["left"], keys=keys, query=query, action=first.get("action"),
                   beforePersonal=first.get("beforePersonal"), scores=first.get("scores"),
                   selectedScore=first.get("selectedScore"),
                   shown=first["top"][:3], committed="".join(p["text"] for p in picks),
                   signal=signal, edits=event.get("edits", 0))


def save(name, rows):
    path = OUT / name
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=f)
    tmp.replace(path)


def predict(resources, rows):
    inputs = "".join(r["left"] + "\t" + r["keys"] + "\n" for r in rows)
    result = subprocess.run([BUILD / "CursorCheck", resources, "--predict"],
                            input=inputs, stdout=subprocess.PIPE, text=True, check=True)
    return [json.loads(line) for line in result.stdout.splitlines()]


def report_periods(rows, since):
    # Keep the old annotations and the full replay intact across changes in typing habits.
    groups = defaultdict(list)
    for row in rows:
        if row["time"]:
            period = "after" if datetime.fromisoformat(row["time"]) >= since else "before"
            groups[period, row["version"], row["model"]].append(row)
    print("local cutoff", since.isoformat())
    for (period, version, model), batch in groups.items():
        counts = Counter(r["signal"] for r in batch)
        kept = [r for r in batch if r["signal"] != "deleted"]
        print(period, version, model, "commits", len(batch), dict(counts),
              "prefix offered/picked", sum(r["prefixOffered"] for r in kept),
              sum(r["prefixPicked"] for r in kept))
        if period == "after":
            for mode, parity in (("full", 0), ("half", 1)):
                chosen = [r for r in batch if r["signal"] in ("explicit", "segmented")
                          and r["query"] == r["keys"] and len(r["keys"]) % 2 == parity]
                print(mode, "active choices", len(chosen), "outside shown top3",
                      sum(r["committed"] not in r["shown"] for r in chosen))
    print("since cutoff", sum(len(b) for (period, _, _), b in groups.items() if period == "after"), "commits")


def compare_reviewed(baseline, rows):
    # Use the same query, caret context and UI for both models. No private lexicon.
    previous = predict(baseline, rows)
    for n in (1, 3):
        pairs = Counter((r["target"] in old[:n], r["target"] in r["replay"][:n])
                        for r, old in zip(rows, previous, strict=True))
        kept = pairs[True, True]
        gained, lost = pairs[False, True], pairs[True, False]
        print(f"paired top{n}", kept + lost, "->", kept + gained, "/", len(rows),
              "gained", gained, "lost", lost)


def main(resources, baseline=None):
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True)
    if not LOG.is_file():
        raise SystemExit("No local IME feedback")
    rows = list(samples(list(read(LOG))))
    by_id = {r["id"]: r for r in rows}
    print("observed", len(rows), dict(Counter(r["signal"] for r in rows)))
    print("half", sum(len(r["keys"]) % 2 for r in rows), "with context", sum(bool(r["left"]) for r in rows))
    marker = OUT / "since.txt"
    if marker.exists():
        report_periods(rows, datetime.fromisoformat(marker.read_text().strip()))
    # These are observations, not gold labels. A later edit to the suffix
    # changes the query, so its original list cannot serve as a comparison.
    active = [r for r in rows if r["signal"] in ("explicit", "segmented")
              and 2 <= len(r["committed"]) <= 12 and len(r["committed"]) == (len(r["keys"])+1)//2]
    save("active.jsonl", active)
    comparable = [r for r in active if r["query"] == r["keys"] and r["beforePersonal"]]
    print("active", len(active), "comparable", len(comparable))
    for field in ("beforePersonal", "shown"):
        print(field, "active selections in top1/3",
              [sum(r["committed"] in r[field][:n] for r in comparable) for n in (1, 3)])
    if resources:
        new = predict(resources, rows)
        for r, candidates in zip(rows, new, strict=True):
            r["replay"] = candidates
        for model in sorted({r["model"] for r in rows}):
            group = [r for r in rows if r["model"] == model and r["query"] == r["keys"]]
            changed = sum(r["shown"][:1] != r["replay"][:1] for r in group)
            print(model, "first changed", changed, "/", len(group))
    # Never promote a default selection. Only explicit annotation IDs are scored.
    groups = defaultdict(list)
    for note in read(OUT / "annotations.jsonl"):
        row = by_id.get(note["id"])
        if row is None:
            continue
        group = note["status"]
        if group not in ("confirmed", "reviewed", "suggested"):
            raise ValueError(group)
        groups[row["left"], row["keys"]].append(dict(row, **note))
    buckets = defaultdict(list)
    for group in groups.values():
        if len({r["target"] for r in group}) > 1:
            buckets["conflict"].extend(group)
            continue
        best = min(group, key=lambda r: ("confirmed", "reviewed", "suggested").index(r["status"]))
        buckets[best["status"]].append(dict(best, event_ids=[r["id"] for r in group]))
    print("distinct", len({(r["left"], r["keys"]) for r in rows}))
    save("observations.jsonl", rows)
    for name in ("confirmed", "reviewed", "suggested", "conflict"):
        batch = buckets[name]
        save(name + ".jsonl", batch)
        print(name, len(batch))
        if not resources or name in ("suggested", "conflict"):
            continue
        comparable = [r for r in batch if r["query"] == r["keys"]]
        for field in ("shown", "replay"):
            print(field, "top1/3", [sum(r["target"] in r[field][:n] for r in comparable)
                                    for n in (1, 3)], "/", len(comparable))
        if baseline and comparable:
            compare_reviewed(baseline, comparable)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--resources", type=Path, help="IME Contents/Resources directory")
    parser.add_argument("--baseline", type=Path, help="compare another resource directory on reviewed inputs")
    args = parser.parse_args()
    if args.baseline and not args.resources:
        parser.error("--baseline requires --resources")
    main(args.resources, args.baseline)
