"""Check the prefix posterior against an independent sum-product calculation."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import numpy as np

from general.eval import Predictor, ROOT
from general.joint_eval import load_decoder
from general.lattice import K, blend_context, ranked
from general.scale_eval import heldout
from general.typing_test import BUILD


def masses(nodes, factors, states, text):
    left, right, a, b = factors
    gate = 1 + np.tanh(states[:-1] @ a + states[1:] @ b)
    chars, unary, edges = [], [], []
    prev = None
    for i, (symbols, v, offset) in enumerate(nodes):
        order = np.argsort(-v, kind="stable")[:K]
        ids = offset + order
        chars.append([symbols[j] for j in order])
        unary.append(v[order].astype(float))
        if prev is not None:
            edges.append((left[prev] * gate[i-1]) @ right[ids].T)
        prev = ids
    # Compute conditional probabilities one character at a time. The final
    # initial may represent more than one reading of the selected character.
    for i in reversed(range(len(edges))):
        unary[i] += np.logaddexp.reduce(edges[i] + unary[i+1], axis=1)
    prob = 1.
    j = None
    for i, ch in enumerate(text):
        if ch not in chars[i]:
            break
        logits = unary[i] + (edges[i-1][j] if j is not None else 0.)
        probs = np.exp(logits - np.logaddexp.reduce(logits))
        prob *= sum(p for c, p in zip(chars[i], probs) if c == ch)
        yield prob
        j = chars[i].index(ch)


def check(resources):
    config = json.loads((resources / "syllables.json").read_text())
    model = Predictor(ROOT / "private" / config.get("encoder", "cursor-balanced"))
    _, factors = load_decoder("half", ROOT / "private/cursor-balanced")
    rows = list(heldout())
    queries = "".join(f"{left}\t{k}\n" for _, left, k, t in rows if len(t) >= 3)
    result = subprocess.run([BUILD/"CursorCheck", resources, "--scores"], input=queries,
                            text=True, stdout=subprocess.PIPE, check=True)
    replies = iter(result.stdout.splitlines())
    stats = Counter()
    for _, left, keys, target in rows:
        raw, h = blend_context(model, keys, left, *model.features(keys, left))
        nodes = [(c, v, model.code[keys[2*i:2*i+2]][2].start)
                 for i, (c, v) in enumerate(raw)]
        independent = "".join(c[v.argmax()] for c, v, _ in nodes)
        joint = ranked(nodes, factors, h, 1)[0]
        stats["total"] += 1
        stats["unary"] += independent == target
        stats["joint"] += joint == target
        stats["fixed"] += independent != target and joint == target
        stats["broken"] += independent == target and joint != target
        if len(target) < 3:
            continue
        items = json.loads(next(replies))
        first = items[0]["text"]
        p = list(masses(nodes, factors, h, first))
        steps = [a / b for a, b in zip(p, [1.] + p)]
        n = next((i for i in range(2, len(p)) if min(steps[:i]) - steps[i] >= .20), None)
        matches = [r for r in items if r["score"].get("boundary")]
        assert len(matches) == int(n is not None), (keys, p)
        if n is None:
            continue
        partial = matches[0]
        assert items[1] == partial and partial["text"] == first[:n]
        assert partial["score"]["final"] <= items[0]["score"]["final"]
        boundary = partial["score"]["boundary"]
        np.testing.assert_allclose([boundary["mass"], boundary["next"]], p[n-1:n+1], atol=5e-5)
        np.testing.assert_allclose([boundary["weakest"], boundary["continuation"]],
                                   [min(steps[:n]), steps[n]], atol=5e-5)
        stats["below_previous_floor"] += int(p[n-1] < .95)
        stats["shown"] += 1
        stats["correct"] += target.startswith(first[:n])
        stats["useful"] += first != target and target.startswith(first[:n])
    assert next(replies, None) is None
    print("PASS", dict(stats))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("resources", type=Path)
    check(parser.parse_args().resources)
