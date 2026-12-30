"""Predict how strongly each source of lexical evidence should affect this step."""
import math
from collections import defaultdict

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from general.key_lexicon import Hints


class WordEvidence(nn.Module):
    def __init__(self, abc, width, *, lex=None):
        super().__init__()
        self.lex = Hints() if lex is None else lex
        self.gate = nn.Sequential(nn.Linear(width, 64), nn.SiLU(), nn.Linear(64, 6))
        nn.init.zeros_(self.gate[-1].weight)
        nn.init.zeros_(self.gate[-1].bias)
        code = np.zeros((128, 128), dtype=np.int64)
        for key, i in abc.index.items():
            if key:
                code[abc.ids[key[0]], abc.ids[key[1]] if len(key) == 2 else 0] = i
        self.register_buffer("code", torch.from_numpy(code), persistent=False)
        start, end = defaultdict(dict), defaultdict(dict)
        for text, k, freq in self.lex.pairs:
            a, b = text
            first = abc.index.get(k[:2])
            if not first or a not in abc.choices[k[:2]]:
                continue
            for second in (k[2:], k[2:3]):
                if b not in abc.choices.get(second, ""):
                    continue
                j = abc.index[second]
                for mapping, key, slot in (
                    (start, (first, j), abc.choices[k[:2]].index(a)+1),
                    (end, (abc.ids[a], j), abc.choices[second].index(b)+1),
                ):
                    mapping[key][slot] = max(freq, mapping[key].get(slot, 0))
        for name, mapping, size in (("begin", start, len(abc.index)),
                                    ("finish", end, len(abc.tokens))):
            values = np.zeros((size, len(abc.index), 2, 2), np.int16)
            for key, matches in mapping.items():
                for rank, (slot, count) in enumerate(sorted(matches.items(), key=lambda v:-v[1])[:2]):
                    values[key][rank] = slot, round(100*math.log1p(count))
            self.register_buffer(name, torch.from_numpy(values), persistent=False)

    def following(self, ids):
        # Examine keys i+2 and i+3 regardless of the selected alignment.
        x = F.pad(ids, (0, 3)).clamp_max(127)
        return self.code[x[:, 2:-1], x[:, 3:]]

    def forward(self, hidden, scores, prev, codes, nxt, english):
        a = self.begin[codes, nxt]
        b = self.finish[prev, codes]
        en = torch.stack((torch.zeros_like(english), english), -1).unsqueeze(-2)
        slots, freq = torch.cat((a, b, en), -2).unbind(-1)
        # Model can suppress, ignore, or favour a hint. A missing hint adds zero.
        weights = self.gate(hidden).float().unflatten(-1, (3, 2))
        groups = [0, 0, 1, 1, 2]
        slope, bias = weights[:, :, groups].unbind(-1)
        delta = torch.tanh(slope) * (freq.float()/200) + bias
        if self.training:
            use = torch.rand((len(hidden), 1, 1), device=hidden.device) >= .25
            delta = delta * use
        return scores.scatter_add(-1, slots.long(), delta * (freq > 0))
