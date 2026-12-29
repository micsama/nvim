"""Random cursor and stopping key. Only committed text is visible as Han."""

import numpy as np


class Windows:
    def __init__(self, cfg, allowed):
        table = cfg["table"]
        self.n = len(table)
        self.initials = sorted(set(k[0] for k in table if k))
        self.chars = "".join(sorted(set("".join(table.values()))))
        cfg.update(initials=self.initials, context_chars=self.chars)
        char_id = {c: self.n + len(self.initials) + i for i, c in enumerate(self.chars)}
        self.allowed = allowed
        self.letters = np.zeros(self.n, np.int32)
        self.context = np.zeros_like(allowed)
        self.mask = np.zeros((len(self.initials), cfg["nclasses"]), bool)
        for i, (k, chars) in enumerate(table.items()):
            if k:
                letter = self.initials.index(k[0])
                self.letters[i] = self.n + letter
                self.context[i, : len(chars)] = [char_id[c] for c in chars]
                self.mask[letter, allowed[i, : len(chars)]] = True

    def sample(self, data, rng):
        ids, y = data[:, 0], data[:, 1]
        size = len(ids)
        length = (ids != 0).sum(1)
        # Keep some entire sentences. Otherwise sample a span and a final key.
        full = rng.random(size) < 0.2
        start = np.where(full, 0, rng.integers(length))
        end = np.where(full, length, rng.integers(start + 1, length + 1))
        half = ~full & (rng.random(size) < 0.5)
        pos = np.arange(ids.shape[1])
        left = pos < start[:, None]
        live = (pos >= start[:, None]) & (pos < end[:, None])
        x = np.where(live, ids, 0)
        x[left] = self.context[ids[left], y[left]]
        target = np.where(live, y, -1)
        tail = (np.flatnonzero(half), end[half] - 1)
        x[tail] = self.letters[ids[tail]]
        target[tail] = self.allowed[ids[tail], y[tail]]
        return np.stack([x, target], 1)
