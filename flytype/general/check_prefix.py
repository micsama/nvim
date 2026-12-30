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
    partition = np.logaddexp.reduce(unary[0])
    prob, result = 1., []
    j = None
    for i, ch in enumerate(text):
        if ch not in chars[i]:
            break
        logits = unary[i] + (edges[i-1][j] if j is not None else 0.)
        probs = np.exp(logits - np.logaddexp.reduce(logits))
        prob *= sum(p for c, p in zip(chars[i], probs) if c == ch)
        result.append(prob)
        j = chars[i].index(ch)
    return partition, result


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
        matches = [r for r in items if r["score"].get("boundary")]
        assert items[1:1+len(matches)] == matches
        # Up to two prefixes, at a softer temperature.
        t = 1.5
        soft = [(c, v / t, o) for c, v, o in nodes]
        partition, p = masses(soft, (factors[0] / t, *factors[1:]), h, first)
        # Phrase and common-word bonuses reweight complete sentences.
        # Paths that are not listed are assumed to earn the average bonus.
        known = [(r["text"], np.exp(r["score"]["raw"] / t - partition),
                  r["score"]["phrase"] + r["score"]["common"]) for r in items
                 if r["score"].get("raw") is not None and not r["score"].get("boundary")]
        typical = sum(q * b for _, q, b in known) / sum(q for _, q, _ in known)
        extra = {text: q * np.expm1((b - typical) / t) for text, q, b in known}
        total = 1 + sum(extra.values())
        for i in range(len(p)):
            p[i] = (p[i] + sum(v for text, v in extra.items() if text.startswith(first[:i+1]))) / total
            p[i] = min(p[i], p[i-1] if i else 1.)
        lengths = [len(r["text"]) for r in matches]
        assert len(lengths) <= 2 and lengths == sorted(set(lengths), reverse=True)
        longer = 0.
        for r, n in zip(matches, lengths):
            assert 2 <= n < len(first) and r["text"] == first[:n]
            assert r["score"]["final"] <= items[0]["score"]["final"]
            boundary = r["score"]["boundary"]
            np.testing.assert_allclose([boundary["mass"], boundary["next"]], p[n-1:n+1], atol=5e-5)
            # Each prefix must add enough beyond the next longer one shown.
            assert p[n-1] - longer >= min(.25, .02 * len(first)) - 5e-5, (keys, lengths, p)
            longer = p[n-1]
        good = [target.startswith(r["text"]) for r in matches]
        size = "long" if len(target) >= 5 else "short"
        stats[size + "_shown"] += len(good)
        stats[size + "_correct"] += sum(good)
        stats[size + "_useful"] += first != target and any(good)
    assert next(replies, None) is None
    print("PASS", dict(stats))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("resources", type=Path)
    check(parser.parse_args().resources)
