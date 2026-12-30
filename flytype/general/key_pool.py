"""How many additional answers can a second model supply without displacing the first?"""
import argparse
from collections import Counter, defaultdict
import json

import torch

from general.check_denoise import decode, load_model
from general.check_keys import probe_groups
from general.key_model import OUT, make_model


def cases(local):
    if local:
        for line in (OUT / "choices.jsonl").open():
            group, left, raw, target = json.loads(line)
            yield group, left, raw, {target}
    else:
        for (group, mode), rows in probe_groups():
            for row in rows:
                yield group, "", row["raw"].lower(), {s.lower() for s in row["targets"]}


def compare(size, local):
    gru, denoiser = make_model("words").eval(), load_model(size)
    groups = defaultdict(Counter)
    rows = list(cases(local))
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        rounds = list(decode(denoiser, [(left, raw) for _, left, raw, _ in batch]))
        for j, (group, left, raw, gold) in enumerate(batch):
            base = [p.text for p in gru.search(left, raw)[:3]]
            options = [[p[1] for p in r[j]] for r in rounds]
            union = set(base).union(*options)
            # Keep two GRU candidates and try the first different final-round choice.
            shortlist = list(dict.fromkeys(base[:2]+options[-1]+base[2:]))[:3]
            groups[group].update(n=1, first=int(base[0] in gold),
                                 top3=int(bool(gold.intersection(base))),
                                 combined3=int(bool(gold.intersection(shortlist))),
                                 pool=int(bool(union.intersection(gold))))
    print(json.dumps(groups, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("size", choices=["small", "medium", "large"])
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    compare(args.size, args.local)
