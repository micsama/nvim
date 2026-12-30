"""Compare plain and jointly trained feedback with the same legal-path decoder."""
import argparse
from collections import Counter, defaultdict
import json
import time

import numpy as np
import torch
from torch.nn.utils.rnn import pad_sequence

from general.check_keys import probe_groups
from general.check_span import cases
from general.check_span_search import exhaustive
from general.check_switch import copy_cases
from general.key_actions import Alphabet, OUT
from general.key_e2e import MODES, Conversion, load, partition


def check():
    torch.manual_seed(141)
    abc = Alphabet({"aa": "甲乙丙", "ab": "一二三", "ba": "你我", "bb": "山海"})
    queries = [("", "a"), ("你", "aa"), ("你我", "aaa"), ("", "ab9ba"), ("山", "9"),
               ("", "baab"), ("", "bb9aa9")]
    ids = pad_sequence([torch.tensor(abc.input(l, r)) for l,r in queries], batch_first=True)
    scores = torch.randn((*ids.shape, abc.legal().shape[1]+1), dtype=torch.double)
    scores.fill_(-torch.inf)
    active = torch.zeros_like(ids, dtype=torch.bool)
    for i, (left, raw) in enumerate(queries):
        for j in range(len(raw)):
            pos = len(left)+1+j
            active[i,pos] = True
            n = 2+len(abc.choices.get(raw[j:j+2], ""))
            scores[i,pos,:n] = torch.randn(n)
    scores[~active] = 0.
    scores.requires_grad_()
    actual = partition(scores, active)
    expected = []
    for i, (_, raw) in enumerate(queries):
        paths = exhaustive(abc, raw, scores[i,active[i]], {})
        expected.append(torch.logsumexp(torch.stack([s for s,_ in paths]), 0))
    expected = torch.stack(expected)
    torch.testing.assert_close(actual, expected)
    da, = torch.autograd.grad(actual.sum(), scores)
    de, = torch.autograd.grad(expected.sum(), scores)
    torch.testing.assert_close(da, de)
    print("path mass and gradients match enumeration", len(queries))
    model = Conversion("feedback")
    model.initialize()
    with np.load(OUT / "switch-data/rows.npz") as data:
        loss = model(torch.from_numpy(data["17"][:16]))
    loss.backward()
    for module in (model.base, model.feedback):
        norm = torch.nn.utils.clip_grad_norm_(module.parameters(), 1., error_if_nonfinite=True)
        assert norm.item() > 0
        print(type(module).__name__, "gradient norm", round(norm.item(), 4))


def report(mode, rows, local):
    model = load(mode)
    if not local:
        rows = rows + list(copy_cases(model.abc))
    stats = defaultdict(Counter)
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        outputs = model.search([(l, r) for _, l, r, _ in batch])
        for (group, left, raw, gold), ranked in zip(batch, outputs, strict=True):
            texts = [t for _, t, *_ in ranked]
            for t in texts:
                model.abc.align(left, raw, t)
            names = [group]
            if local:
                names.append("local")
            elif not group.startswith("copy-"):
                names.append("mixed" if group.startswith("mixed-dev/") else "dialogue")
            for name in names:
                stats[name].update(n=1, first=int(texts[0] in gold), three=int(not gold.isdisjoint(texts)))
    for group, values in sorted(stats.items()):
        print(mode, group, json.dumps(values), flush=True)


def bench(mode):
    model = load(mode)
    times = []
    for _, rows in probe_groups(6):
        for r in rows:
            raw = r["raw"].lower()
            for i in range(1, min(len(raw), 32)+1):
                start = time.perf_counter()
                model.search([("", raw[:i])])
                times.append(1000*(time.perf_counter()-start))
    print(mode, "ms P50 P95", np.percentile(times[10:], [50,95]).round(2).tolist())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("modes", metavar="MODE", nargs="*")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--bench", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    if not args.modes:
        check()
    rows = list(cases(args.local)) if args.modes and not args.bench else []
    for mode in args.modes:
        if mode not in MODES:
            parser.error(f"expected one of {MODES}")
        if args.bench:
            bench(mode)
        else:
            report(mode, rows, args.local)
