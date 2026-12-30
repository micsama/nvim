"""Check Swift/Python ranking on exact matches, competing answers and prefixes."""
import argparse
import json
from pathlib import Path
import subprocess
from general.phrase_counts import bonuses, load
from general.eval import Predictor, ROOT
from general.joint_eval import load_decoder
from general.lattice import blend_context, ranked
from general.typing_test import BUILD


def decode(resources, queries):
    entries = "".join(left + "\t" + keys + "\n" for left, keys in queries)
    result = subprocess.run([BUILD / "CursorCheck", resources, "--decode"], input=entries,
                            text=True, capture_output=True, check=True)
    return [json.loads(row) for row in result.stdout.splitlines()]


def check(base, augmented):
    prior = load()
    for name in ("edges.bin", "syllables.bin", "readings.json"):
        assert (base / name).read_bytes() == (augmented / name).read_bytes()
    keys = list(prior)
    assert keys == sorted(keys) and min(map(len, keys)) >= 5
    examples = keys[::101] + keys[-1:] + [k for k, v in prior.items() if len(v) > 1][::5]
    examples += ["wom", "nihc", "libd"] + [k+"aa" for k in examples[:100]]
    queries = [(left, k) for k in examples for left in ("", "今天")]
    expected = decode(base, queries)
    actual = decode(augmented, queries)
    config = json.loads((augmented / "syllables.json").read_text())
    model = Predictor(ROOT / "private" / config.get("encoder", "cursor-balanced"))
    _, factors = load_decoder("half", ROOT / "private/cursor-balanced")
    for (left, k), before, after in zip(queries, expected, actual, strict=True):
        reference = before
        if k in prior:
            raw, h = blend_context(model, k, left, *model.features(k, left))
            nodes = [(c, v, model.code[k[2*i:2*i+2]][2].start) for i, (c, v) in enumerate(raw)]
            reference = ranked(nodes, factors, h, 3, phrases=bonuses(prior, k), contextual=bool(left))
        assert reference == after, (k, before, reference, after)
        assert len(after) == len(set(after))
    print("PASS  top three candidates", len(queries), "queries, shared weights")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base", type=Path)
    parser.add_argument("augmented", type=Path)
    args = parser.parse_args()
    check(args.base, args.augmented)
