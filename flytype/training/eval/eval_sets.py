"""Evaluation inputs of the joint model: frozen benchmark splits, mixed-script dev
cases and reviewed local feedback. Shared by check_transduce and older replays."""
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from training.corpus.dataset import ROOT
from training.model.key_actions import Alphabet, OUT

LOG = Path(os.getenv("FLY_FEEDBACK", Path.home() / "Library/Application Support/FlypyLab/Feedback")) / "ime.jsonl"
DEV = ROOT / "private/benchmark-v1"
TYPING = ROOT / "private/typing-test"
REVIEW = OUT.parent / "review/4b"


def read(path):
    if path.exists():
        with path.open() as f:
            for line in f:
                if line.endswith("\n") and line.strip():
                    yield json.loads(line)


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


def probe_groups(limit=200):
    groups = defaultdict(list)
    for line in (OUT.parent / "mixed-v1/dev.jsonl").open():
        row = json.loads(line)
        tail = "half" if row["mask"].count("Z") % 2 else "full"
        groups[row["group"], tail].append(row)
    for group, rows in sorted(groups.items()):
        rows.sort(key=lambda r: sha256((r["raw"] + r["mask"]).encode()).digest())
        yield group, rows[:limit]


def copy_cases(abc):
    rows = [json.loads(line) for line in (OUT.parent / "mixed-v1/dev.jsonl").open()]
    # Limit to words explicitly reserved for English dev. Exclude strings
    # that cannot legally map to an all-Han alternative.
    words = {r["raw"].lower() for r in rows if r["group"] == "english"}
    pairs = set()
    for r in rows:
        if r["group"] != "mixed":
            continue
        for text in r["targets"]:
            for m in re.finditer("[a-zA-Z0-9]+", text):
                start = m.start()
                raw = m.group().lower()
                if not start or text[start-1].isascii() or raw not in words:
                    continue
                if all(abc.choices.get(raw[i:i+2]) for i in range(0, len(raw), 2)):
                    pairs.add((text[max(0, start-12):start].lower(), raw))
    # Retain at most one context per spelling, independent of any model.
    selected = {}
    for left, raw in sorted(pairs, key=lambda p: sha256("|".join(p).encode()).digest()):
        selected.setdefault(raw, left)
    for raw, left in selected.items():
        yield "copy-empty", "", raw, {raw}
        yield "copy-left", left, raw, {raw}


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


def clean(events=None):
    abc = Alphabet(json.loads((OUT/"table.json").read_text()))
    targets = defaultdict(lambda: defaultdict(set))
    excluded = Counter()
    blocked = set()

    def add(group, row, target):
        key = row["left"], row["keys"]
        try:
            abc.align(*key, target)
        except (ValueError, KeyError):
            excluded[group + "-unaligned"] += 1
            blocked.add(key)
            return
        targets[key][group].add(target)

    for r in read(TYPING/"badcases.jsonl"):
        if r.get("target") and not r.get("wrongKeys"):
            add("badcase", r, r["target"])
        else:
            blocked.add((r["left"], r["keys"]))
    for group in ("confirmed", "reported"):
        for r in read(REVIEW/(group+".jsonl")):
            add(group, r, r["target"])
    for r in read(REVIEW/"annotations-v1.jsonl"):
        if r["status"] in ("mixed", "skip", "unknown"):
            blocked.add((r["left"], r["keys"]))
        elif r["status"] in ("multiple", "confirmed"):
            for answer in r["answers"]:
                add(r["status"], r, answer)
    for r in read(REVIEW/"audit-v1.jsonl"):
        if r["review"] in ("accept", "correct") and r.get("review_target"):
            add("reviewed", r, r["review_target"])
        elif r["review"] == "uncertain":
            blocked.add((r["left"], r["keys"]))

    defaults = defaultdict(Counter)
    for r in samples(list(read(LOG)) if events is None else events):
        if r["edits"] or r["keys"] != r["query"] or r["signal"] == "deleted":
            excluded["edited-or-deleted"] += 1
            continue
        if r["signal"] in ("default", "space"):
            day = datetime.fromisoformat(r["time"]).astimezone().date().isoformat()
            defaults[day][r["left"], r["keys"]] += 1
        elif r["signal"] in ("explicit", "alternate", "segmented", "legacy-segmented"):
            group = "segmented" if r["pickCount"] > 1 else "selected"
            add(group, r, r["committed"])

    for day, counts in sorted(defaults.items()):
        print(day, "unlabelled defaults", sum(counts.values()), "distinct", len(counts),
              "repeated", sum(n > 1 for n in counts.values()))
    rows = []
    for key, groups in targets.items():
        # An explicit user correction supersedes an older observation.
        group = next(g for g in ("badcase", "confirmed", "multiple", "reported",
                                 "reviewed", "selected", "segmented") if g in groups)
        if key in blocked and group not in ("badcase", "confirmed", "multiple"):
            excluded["uncertain"] += 1
            continue
        answers = groups[group]
        if group in ("selected", "segmented"):
            answers = set.union(*groups.values())
        if len(answers) > 1 and group != "multiple":
            excluded["conflict"] += 1
            continue
        rows.append(dict(group=group, mode="local", left=key[0], keys=key[1],
                         targets=sorted(answers)))
    print("excluded", dict(excluded))
    return rows
