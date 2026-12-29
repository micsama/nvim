from pathlib import Path
import sys


def load(path):
    data = {}
    for line in Path(path).read_text().splitlines():
        domain, code, word, top, separate, choices, live = line.split("\t")
        data.setdefault(domain, {})[(code, word)] = (top, separate, choices.split(","), live.split(","))
    return data


before, after = map(load, sys.argv[1:])
for group in ("idioms", "mdn4"):
    rows = after[group]
    old, new, recall, fixes, losses = 0, 0, 0, 0, 0
    errors = []
    for key, (prediction, _, options, _) in rows.items():
        word = key[1]
        prior = before[group][key][0]
        old += prior == word
        new += prediction == word
        recall += word in options
        fixes += prior != word and prediction == word
        losses += prior == word and prediction != word
        if word != prediction:
            errors.append((word, prediction))
    print(group, len(rows), "first before/after", old, new, "top9", recall,
          "gains/losses", fixes, losses)
    if group == "idioms":
        print("misses", errors)

pairs = [(k[1], *v) for k, v in after["mdn2"].items() if v[1] != "-"]
print("mdn2 comparable", len(pairs), "different", sum(j != s for _, j, s, _, _ in pairs))
print("joint/split first", sum(j == t for t, j, *_ in pairs),
      sum(s == t for t, _, s, *_ in pairs),
      "split gains/losses", sum(j != t == s for t, j, s, *_ in pairs),
      sum(j == t != s for t, j, s, *_ in pairs))
print("joint vs merged, top9", sum(t in opts for t, _, _, opts, _ in pairs),
      sum(t in live for t, _, _, _, live in pairs),
      "added", sum(opts != live for _, _, _, opts, live in pairs),
      "changed first", sum(j != live[0] for _, j, _, _, live in pairs))
for (key, _), (joint, split, _, live) in after["probe"].items():
    print("observation", key, "joint", joint, "split", split, "options", live[:3])
