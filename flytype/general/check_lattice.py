"""Tiny exhaustive reference for the joint decoding experiments."""
from itertools import product

import numpy as np
from general.lattice import decode, decode_refined, ranked
from general.common_words import bonus


def check():
    assert bonus("甲乙丙丁", {"甲乙", "乙丙丁"}) == 1.2
    assert bonus("甲乙丙丁", {"甲乙", "乙丙", "丙丁"}) == 1.2
    assert bonus("甲乙丙丁", {"乙丙"}) == .6
    # The fourth path can win after reranking. An unseen common word cannot enter.
    nodes = [("甲", np.zeros(1), 0), ("乙丙丁戊", np.array([0., -.1, -.2, -.3]), 1)]
    factors = [np.zeros((5, 1))]*2
    assert ranked(nodes, factors, None, 3) == ["甲乙", "甲丙", "甲丁"]
    assert ranked(nodes, factors, None, 3, words={"甲戊", "甲己"}) == ["甲戊", "甲乙", "甲丙"]
    assert ranked(nodes, factors, None, 3, words={"甲戊"}, phrases=[("甲丁", 1.)])[0] == "甲丁"
    rng = np.random.default_rng(17)
    for n in range(1, 7):
        states = rng.normal(size=(n, 5))
        left, right, a, b, far_left, far_right = [
            rng.normal(size=(size, 4)) for size in (18, 18, 5, 5, 18, 18)
        ]
        factors = [left, right, a, b]
        gate = 1 + np.tanh(states[:-1] @ a + states[1:] @ b)
        scores = [("abc"[:k], rng.normal(size=k), i*3)
                  for i, k in enumerate([3, 2, 1, 2, 3, 2][:n])]
        choices = [range(len(row[0])) for row in scores]

        def score(path):
            ids = [i*3 + j for i, j in enumerate(path)]
            total = sum(row[1][j] for row, j in zip(scores, path))
            for i in range(1, n):
                total += (left[ids[i-1]] * gate[i-1]) @ right[ids[i]]
            if second:
                for i in range(2, n):
                    total += far_left[ids[i-2]] @ far_right[ids[i]]
            return total

        for second in (False, True):
            weights = factors + ([far_left, far_right] if second else [])
            best = max(product(*choices), key=score)
            assert decode(scores, weights, states) == "".join("abc"[j] for j in best)
        second = False
        best3 = sorted(product(*choices), key=score, reverse=True)[:3]
        assert ranked(scores, factors, states, 3) == ["".join("abc"[j] for j in path) for path in best3]
        unary = "".join(c[v.argmax()] for c, v, _ in scores)
        assert decode_refined(scores, [left*0, right, a, b], states) == unary


if __name__ == "__main__":
    check()
