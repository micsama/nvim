"""Compare exact top-three strings and prefix mass against tiny exhaustive examples."""
from collections import defaultdict
from heapq import nlargest
import math

import numpy as np
import torch

from general.key_actions import Alphabet
from general.span_search import decode, prefix_logp


def exhaustive(abc, raw, lp, pairs, i=0, prev=0):
    if i == len(raw):
        yield 0., ""
        return
    code = raw[i:i+2]
    arcs = [(raw[i], 1, 0, lp[i,0])]
    for slot, c in enumerate(abc.choices.get(code,""), 2):
        value = lp[i,slot] + (lp[i+1,1] if len(code) == 2 else 0.)
        arcs.append((c, len(code), slot, value + pairs.get(i-2, {}).get((prev,slot),0.)))
    for c, width, slot, value in arcs:
        for score, text in exhaustive(abc, raw, lp, pairs, i+width, slot):
            yield score+value, c+text


def check():
    abc = Alphabet({"aa":"甲乙丙丁戊", "ab":"一二三四", "ba":"你我他", "bb":"山海"})
    rng = np.random.default_rng(17)
    legal = abc.legal()
    tested = 0
    for raw in ("a","aa","aaa","aaaa","aabab","ababaabb","baaabaa","bbbaa","aa9abb","aaababaa"):
        choices = [abc.choices.get(raw[i:i+2], "") for i in range(len(raw))]
        for _ in range(8):
            valid = legal[[abc.code(raw, i) for i in range(len(raw))]] >= 0
            valid = np.insert(valid, 1, True, axis=1)
            lp = torch.tensor(np.where(valid, rng.standard_normal(valid.shape), -np.inf)).log_softmax(-1)
            pairs = defaultdict(dict)
            for i in range(len(raw)-2):
                if choices[i] and choices[i+2]:
                    for _ in range(9):
                        a = int(rng.integers(len(choices[i])))+2
                        b = int(rng.integers(len(choices[i+2])))+2
                        pairs[i][a,b] = float(rng.uniform(-6,6))
            all_paths = list(exhaustive(abc, raw, lp.numpy(), pairs))
            expected = nlargest(3, all_paths)
            result = decode(abc, raw, lp, pairs)
            assert [p[1] for p in expected] == [p[1] for p in result]
            np.testing.assert_allclose([p[0] for p in expected], [p[0] for p in result])
            text = result[0][1]
            logp, spans = prefix_logp(abc, raw, text, lp, pairs)
            assert sum(s[2] for s in spans) == len(raw)
            total = sum(math.exp(s) for s,t in all_paths)
            gold = [sum(math.exp(s) for s,t in all_paths if t.startswith(text[:n]))/total
                    for n in range(1,len(text)+1)]
            np.testing.assert_allclose(np.exp(logp.cumsum()), gold, atol=1e-10)
            tested += 1
    print(tested, "exhaustive comparisons passed")


if __name__ == "__main__":
    torch.set_num_threads(1)
    check()
