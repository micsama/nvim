"""Measure weight rounding on held-out input. Decoding still runs in float32."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from safetensors.numpy import load_file, save_file

from general.dataset import ROOT
from general.eval_cursor import spans

MODEL = ROOT / "private/cursor-modern-mean-pairs"


def roundtrip(w, group):
    # Two FP16 values (minimum and step) per group along the input dimension.
    x = w.astype(np.float32).reshape(-1, group)
    low = x.min(1, keepdims=True)
    step = ((x.max(1, keepdims=True) - low) / 15).astype(np.float16).astype(np.float32)
    q = np.rint((x - low) / np.where(step > 0, step, 1)).clip(0, 15)
    recovered = (low + q * step).astype(np.float16).reshape(w.shape)
    return recovered, w.size // 2 + 4 * len(x)


def inputs():
    records = []
    for name in ("lccc/dev.tsv", "tatoeba/aligned.tsv"):
        for line in (ROOT / "data/corpus" / name).read_text().splitlines():
            split, keys, text, *_ = line.split("\t")
            if split == "dev":
                records.append((keys, text))
    for keys, text in records:
        yield "full", "", keys, text
    for left, keys, text in spans(records):
        yield "span", left, keys, text
        yield "half", left, keys[:-1], text


def decode(folder, payload):
    res = folder / "resources"
    subprocess.run([sys.executable, "general/export.py", "--cursor", "--checkpoint",
                    folder / MODEL.name, "--lattice", "private/lattice-half",
                    "--words", "--phrases", "--out", res], cwd=ROOT, check=True)
    shutil.copy(ROOT / "cursor/assets/readings.json", res)
    out = subprocess.run([ROOT / "build/CursorCheck", res, "--decode"],
                         input=payload, text=True, stdout=subprocess.PIPE, check=True)
    return [json.loads(line) for line in out.stdout.splitlines()]


def main():
    rows = list(inputs())
    payload = "".join(f"{left}\t{keys}\n" for _, left, keys, _ in rows)
    original = load_file(MODEL / "encoder.safetensors")
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
        folder = Path(tmp)
        dest = folder / MODEL.name
        dest.mkdir()
        shutil.copy(MODEL / "config.json", dest)
        (folder / "cursor-balanced").symlink_to(ROOT / "private/cursor-balanced")
        for group in (0, 64, 32):
            weights, size = {}, 0
            for name, w in original.items():
                value, n = roundtrip(w, group) if group and w.ndim == 2 else (w, w.nbytes)
                weights[name] = value
                size += n
            save_file(weights, dest / "encoder.safetensors")
            pred = decode(folder, payload)
            if not group:
                baseline = pred
            print("group", group, "estimated encoder bytes", size, flush=True)
            for label in ("full", "span", "half"):
                pairs = [(y, a, b) for (kind, _, _, y), a, b in zip(rows, baseline, pred, strict=True)
                         if kind == label]
                print(label, len(pairs), "top1", sum(b[:1] == [y] for y, a, b in pairs),
                      "top3", sum(y in b for y, a, b in pairs),
                      "changed", sum(a[:1] != b[:1] for y, a, b in pairs),
                      "fixed", sum(a[:1] != [y] == b[:1] for y, a, b in pairs),
                      "broken", sum(a[:1] == [y] != b[:1] for y, a, b in pairs), flush=True)


if __name__ == "__main__":
    main()
