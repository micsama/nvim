from collections import Counter
import json, re


def collisions(rows):
    counts = Counter()
    for r in rows:
        if r["split"] != "train":
            continue
        for m in re.finditer("Z+", r["mask"]):
            i, j = m.span()
            for a in range(i, j, 2):
                for b in range(a + 2, min(j, a + 12) + 1, 2):
                    counts[r["keys"][a:b]] += 1
    return counts
