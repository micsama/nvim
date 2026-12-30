"""Score continuation checkpoints with or without transitions, at fixed context weight."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from general.benchmark_eval import OUT, measure
from general.dataset import ROOT
from general.scale_eval import decode
from general.typing_test import BUILD


def evaluate(checkpoint, checker, split, transitions=True, top_k=None):
    rows = list(map(json.loads, (OUT/f"{split}.jsonl").open()))
    queries = [(r["left"], r["keys"]) for r in rows]
    with TemporaryDirectory() as td:
        res = Path(td)
        edges = checkpoint/"decoder" if (checkpoint/"decoder").is_dir() else ROOT/"private/lattice-half"
        subprocess.run([sys.executable, ROOT/"general/export.py", "--cursor", "--checkpoint",
                        checkpoint, "--lattice", edges, "--out", res], check=True)
        shutil.copy(ROOT/"cursor/assets/readings.json", res)
        if top_k is not None:
            path = res/"syllables.json"
            path.write_text(json.dumps(dict(json.loads(path.read_text()), topK=top_k)))
        if not transitions:
            # Remove only the transition scores, retaining exactly the same search,
            # mixture of contextual and unconditional logits, and top-k pruning.
            path = res/"edges.bin"
            path.write_bytes(bytes(path.stat().st_size))
        with ThreadPoolExecutor(max_workers=2) as pool:
            groups = [queries[i:i+4096] for i in range(0, len(rows), 4096)]
            results = [r for batch in pool.map(lambda q: decode(res, q, checker), groups) for r in batch]
    hits = bytes(bool(pred and pred[0] in row["targets"]) for pred, row in zip(results, rows, strict=True))
    return measure(rows, results), hits


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--split", choices=["dev", "test", "local"], default="dev")
    parser.add_argument("--checker", type=Path, default=BUILD/"CursorCheck")
    decoder = parser.add_mutually_exclusive_group()
    decoder.add_argument("--no-crf", action="store_true")
    decoder.add_argument("--top-k", type=int, help="Number of retained readings per input position")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.top_k is not None and args.top_k < 1:
        parser.error("--top-k must be positive")
    scores, hits = evaluate(args.checkpoint, args.checker, args.split, not args.no_crf, args.top_k)
    args.out.mkdir(parents=True, exist_ok=True)
    suffix = "-direct" if args.no_crf else f"-k{args.top_k}" if args.top_k else ""
    dest = args.out/f"{args.checkpoint.name}{suffix}-{args.split}"
    dest.with_suffix(".json").write_text(json.dumps(scores, indent=2))
    dest.with_suffix(".bits").write_bytes(hits)
    print(dest.name, dict(sum(scores.values(), Counter())), flush=True)
