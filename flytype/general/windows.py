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

    def sliding(self, data, rng, context_limit, *, whole=False, half_rate=.4):
        """One window per row, no row subsampling. Encode only visible Han and keys."""
        ids, y = data[:, 0], data[:, 1]
        lengths = (ids != 0).sum(1)
        if whole:
            size = lengths
        else:
            # Keep complete utterances, favour short chunks, retain varied lengths.
            mix = rng.random(len(ids))
            short = rng.integers(np.minimum(2, lengths), np.minimum(4, lengths) + 1)
            size = np.where(mix < .25, lengths,
                            np.where(mix < .8, short, rng.integers(1, lengths + 1)))
        start = rng.integers(lengths - size + 1)
        left = np.where(rng.random(len(ids)) < .5, 0, np.minimum(start, context_limit))
        pos = np.arange(ids.shape[1])[None, :]
        index = np.minimum(start[:, None] - left[:, None] + pos, ids.shape[1] - 1)
        codes = np.take_along_axis(ids, index, axis=1)
        target = np.take_along_axis(y, index, axis=1)
        prefix = pos < left[:, None]
        end = left + size
        codes[prefix] = self.context[codes[prefix], target[prefix]]
        codes[pos >= end[:, None]] = 0
        target[prefix | (pos >= end[:, None])] = -1
        half = rng.random(len(ids)) < half_rate
        tail = (np.flatnonzero(half), end[half] - 1)
        target[tail] = self.allowed[codes[tail], target[tail]]
        codes[tail] = self.letters[codes[tail]]
        return np.stack([codes, target], axis=1).astype(np.int32, copy=False)

    def paired_tails(self, data, rng, limit):
        """Same multi-syllable prefix twice, with and without its last key."""
        lengths = (data[:, 0] != 0).sum(1)
        valid = np.flatnonzero(lengths >= 2)
        idx = rng.choice(valid, min(limit, len(valid)), replace=False)
        full = data[idx]
        end = rng.integers(2, lengths[idx] + 1)
        future = np.arange(data.shape[2]) >= end[:, None]
        full[:, 0][future] = 0
        full[:, 1][future] = -1
        half = full.copy()
        row, last = np.arange(len(idx)), end - 1
        code = full[row, 0, last]
        half[row, 0, last] = self.letters[code]
        # The lattice uses the position inside the merged initial's bucket.
        starts = self.mask.argmax(1)
        gold = self.allowed[code, full[row, 1, last]]
        half[row, 1, last] = gold - starts[half[row, 0, last] - self.n]
        return np.concatenate([full, half])

    def lattice_choices(self):
        """Full syllables and their initials share one table of output IDs."""
        groups = [np.flatnonzero(mask) for mask in self.mask]
        size = max(map(len, groups))
        rows = np.full((self.n + len(groups), size), -1, np.int32)
        rows[:self.n, :self.allowed.shape[1]] = self.allowed
        for i, ids in enumerate(groups):
            assert ids[-1] - ids[0] + 1 == len(ids)
            rows[self.n + i, :len(ids)] = ids
        return rows

    def multi_targets(self, data, rng, limit, paths, context_limit=0):
        """Group observed paths by input, independently for full and partial keys."""
        from collections import Counter

        pool = self.paired_tails(data, rng, len(data))
        n = len(pool) // 2
        if context_limit:
            # Fixed Han has one representation regardless of how it was committed.
            # Leave at least two undecided syllables for the pairwise decoder.
            ends = (pool[:n, 0] != 0).sum(1)
            cut = rng.integers(0, np.minimum(context_limit, ends - 2) + 1)
            cut[rng.random(n) < .45] = 0
            left = np.arange(data.shape[2]) < np.tile(cut, 2)[:, None]
            x, y = pool[:, 0], pool[:, 1]
            x[left] = self.context[x[left], y[left]]
            y[left] = -1
        limit = min(limit, n)
        chosen = np.concatenate([pool[:limit], pool[n:n+limit]])
        groups = {x.tobytes(): Counter() for x in chosen[:, 0]}
        for x, y in pool:
            group = groups.get(x.tobytes())
            if group is not None:
                group[y.tobytes()] += 1
        # Keep an observed reference in column one. Other complete answers
        # participate only if all their positions occur on the current lattice.
        # Store counts in a separate channel. All training buckets are >= K long.
        assert paths <= data.shape[2]
        result = np.full((len(chosen), 2 + paths, data.shape[2]), -1, np.int32)
        result[:, :2] = chosen
        result[:, -1] = 0
        for row in result:
            counts = groups[row[0].tobytes()]
            first = row[1].tobytes()
            extra = [p for p, _ in counts.most_common(paths) if p != first]
            for j, p in enumerate([first] + extra[:paths-1]):
                row[1+j] = np.frombuffer(p, dtype=np.int32)
                row[-1, j] = counts[p]
        return result
