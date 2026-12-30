"""Mac only. Compare explicit targets; report unlabelled defaults separately."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json

from general.check_dialogue import report
from general.key_actions import Alphabet, OUT
from general.typing_test import LOG, OUT as TYPING, read, samples

REVIEW = OUT.parent / "review/4b"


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


def prefix_examples():
    """Only explicitly selected multi-character boundaries with unchanged keys."""
    events = list(read(LOG))
    targets = {(r["left"], r["keys"]): r["targets"] for r in clean(events)}
    first = {e["id"]: e["picks"][0] for e in events if e.get("picks")}
    counts, choices = Counter(), set()
    for r in samples(events):
        key = r["left"], r["keys"]
        if r["pickCount"] < 2 or r["edits"] or r["signal"] == "deleted":
            continue
        if r["keys"] != r["query"] or r["committed"] not in targets.get(key, ()):
            continue
        p = first[r["id"]]
        counts["segmented"] += 1
        if len(p["text"]) == 1:
            counts["single"] += 1
        elif (p.get("selectedScore") or {}).get("boundary") and p.get("action") in ("select", "click"):
            choices.add((*key, p["text"]))
    print("first selections", dict(counts), "distinct explicit prefixes", len(choices))
    return sorted(choices)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compare", choices=["small", "medium", "large", "refine"])
    args = parser.parse_args()
    report(clean(), args.compare)
