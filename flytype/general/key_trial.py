"""Local JSON-lines interface for the Mac comparison window. No input is stored."""
import argparse
from functools import lru_cache
import json
import re
import sys
import time

import numpy as np
import torch

from general.check_denoise import decode, load_model
from general.check_keys import probe_groups
from general.key_denoise import CONT, MASK, SIZES, OUT
from general.key_model import make_model
from general.span_search import Decoder

denoiser = lru_cache(maxsize=3)(load_model)
decoder = lru_cache(maxsize=1)(Decoder)


@lru_cache(maxsize=1)
def autoregressive():
    return make_model("words").eval()


def elapsed(start):
    return (time.perf_counter()-start)*1000


def compare(left, raw, size):
    if not re.fullmatch("[A-Za-z0-9]{1,64}", raw):
        raise ValueError("请输入 1 到 64 个英文字母或数字")
    if size not in SIZES or not (OUT/f"denoise-{size}/model.safetensors").exists():
        raise ValueError("此尺寸的权重还没有同步到 Mac")
    model = denoiser(size)
    trace, rows = [], []
    start = time.perf_counter()
    for (ranked,) in decode(model, [(left, raw)], trace=trace):
        ms = elapsed(start)
        visible = trace[-1][0]
        kept = "".join("□" if t == MASK else "·" if t == CONT else model.abc.tokens[t]
                       for t in visible)
        rows.append(dict(visible=kept, choices=[p[1] for p in ranked], ms=ms))
        start = time.perf_counter()
    other = autoregressive()
    start = time.perf_counter()
    paths = other.search(left, raw)
    answer = dict(rounds=rows, gru=[p.text for p in paths[:3]], gruMS=elapsed(start))
    if (OUT / "span-large/model.safetensors").exists():
        weights = OUT / "switch-large"
        ready = all((weights / f).is_file() for f in ("model.safetensors", "rank-counts.json", "rank.json"))
        mode = "direct" if (OUT / "direct-large/model.safetensors").is_file() else "joint"
        net = decoder("rank" if ready else mode)
        start = time.perf_counter()
        choices, cuts = net.trial(left, raw)
        answer.update(refined=choices, prefixes=cuts, refinedMS=elapsed(start))
    return answer


def benchmark(size):
    # Replay one key at a time instead of batching independent sentences.
    model = denoiser(size)
    readings = []
    for _, cases in probe_groups(6):
        for case in cases:
            raw = case["raw"].lower()
            for end in range(1, 1+min(len(raw), 32)):
                start = time.perf_counter()
                readings.append([elapsed(start) for _ in decode(model, [("", raw[:end])])])
    rows = np.array(readings)[10:]
    print(size, len(rows), "single-thread ms, cumulative p50/p95 by round",
          np.percentile(rows, [50, 95], axis=0).round(2).tolist())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bench", choices=SIZES)
    args = parser.parse_args()
    torch.set_num_threads(1)
    if args.bench:
        benchmark(args.bench)
    else:
        for line in sys.stdin:
            try:
                reply = compare(**json.loads(line))
            except (ValueError, FileNotFoundError) as e:
                reply = {"error": str(e)}
            print(json.dumps(reply, ensure_ascii=False), flush=True)
