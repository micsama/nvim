"""Check input/label separation at all stopping positions on a short fixture."""

import numpy as np
from general.windows import Windows


def main():
    # Two distinct readings share the same first key.
    cfg = dict(table={"": "", "ni": "你拟", "na": "拿", "hc": "好"}, nclasses=4)
    allowed = np.array([[0, -1], [0, 1], [2, -1], [3, -1]], np.int32)
    w = Windows(cfg, allowed)
    data = np.repeat(
        np.array([[[1, 3, 2, 1, 0], [1, 0, 0, 0, -1]]], np.int32), 2000, axis=0
    )
    seen = set()
    for x, y in w.sample(data, np.random.default_rng(1)):
        start, end = np.flatnonzero(y >= 0)[[0, -1]]
        half = x[end] >= w.n
        seen.add((start, end, half))
        assert np.all(x[end + 1 :] == 0) and np.all(y[end + 1 :] == -1)
        assert np.all(y[:start] == -1)
        prefix = "".join(w.chars[j - w.n - len(w.initials)] for j in x[:start])
        assert prefix == "拟好拿你"[:start]
        for j in range(start, end + 1):
            code, target = data[0, :, j]
            if j == end and half:
                assert x[j] == w.letters[code] and y[j] == allowed[code, target]
                assert w.mask[x[j] - w.n, y[j]]
            else:
                assert x[j] == code and y[j] == target
    assert len(seen) == 20 and w.letters[1] == w.letters[2]
    print("PASS  20 cursor / stop-key combinations, left labels masked, future hidden")
    check_sliding(w, data)
    pairs = w.paired_tails(data, np.random.default_rng(17), 100)
    choices = w.lattice_choices()
    full, half = np.split(pairs, 2)
    for a, b in zip(full, half):
        j = np.count_nonzero(a[0]) - 1
        assert j >= 1 and np.array_equal(a[:, :j], b[:, :j])
        assert np.all(b[0, j+1:] == 0) and np.all(b[1, j+1:] == -1)
        assert b[0, j] == w.letters[a[0, j]]
        assert choices[b[0, j], b[1, j]] == allowed[a[0, j], a[1, j]]
    assert np.array_equal(data[0, 0], [1, 3, 2, 1, 0])
    print("PASS  100 paired lattice examples, unchanged prefix and gold reading")
    # Two full codes differ, but both spellings are acceptable for the same initial.
    examples = np.zeros((6, 2, 8), np.int32)
    examples[:, 0, 0] = 3
    examples[:, 0, 1] = [1, 1, 1, 1, 2, 2]
    examples[:, 1, 2:] = -1
    full, half = np.split(w.multi_targets(examples, np.random.default_rng(17), 6, 8), 2)
    assert np.all(full[:, -1, 1:] == 0)
    assert np.all(np.sort(half[:, -1, :2], axis=1) == [2, 4])
    assert np.all(np.sort(half[:, 1:3, 1], axis=1) == [0, 2])
    print("PASS  distinct full codes, shared initial with two attested readings")
    rows = w.multi_targets(data, np.random.default_rng(17), 100, 4, context_limit=2)
    full, half = np.split(rows, 2)
    cuts = set()
    for a, b in zip(full, half):
        end = np.count_nonzero(a[0])
        cut = np.count_nonzero(a[0] >= len(choices))
        cuts.add(cut)
        assert end - cut >= 2 and np.array_equal(a[:, :end-1], b[:, :end-1])
        assert np.all(a[1:-1, :cut] == -1)
        assert np.array_equal(a[0, :cut], w.context[data[0, 0, :cut], data[0, 1, :cut]])
        assert np.all(a[1, cut:end] >= 0)
    assert cuts == {0, 1, 2}
    print("PASS  fixed Han masked for full and partial keys, two or more live syllables")


def check_sliding(w, data):
    rng = np.random.default_rng(71)
    original = data.copy()
    assert np.array_equal(w.sliding(data, rng, 1, whole=True, half_rate=0), original)
    # Encode all four distinct characters so that a wrong offset cannot pass.
    def decode(x, y):
        if y == -1:
            return w.chars[x - w.n - len(w.initials)]
        label = w.allowed[x, y] if x < w.n else y
        return "你拟拿好"[label]
    first = w.sliding(data, rng, 1)
    assert not np.array_equal(first, w.sliding(data, rng, 1))
    observed = set()
    for ids, labels in first:
        end = np.count_nonzero(ids)
        cut = np.flatnonzero(labels >= 0)[0]
        assert cut <= 1 and np.all(labels[cut:end] >= 0)
        assert np.all(ids[end:] == 0) and np.all(labels[end:] == -1)
        assert np.all(ids[:cut] >= w.n + len(w.initials))
        assert np.all(ids[cut:end-1] < w.n)
        half = ids[end-1] >= w.n
        if half:
            assert w.mask[ids[end-1] - w.n, labels[end-1]]
        s = "".join(decode(x, y) for x, y in zip(ids[:end], labels[:end]))
        assert s in "拟好拿你"
        observed.add((s, cut, half))
    for half in (False, True):
        assert ("好拿", 0, half) in observed and ("拟好拿", 1, half) in observed
    assert np.array_equal(data, original)
    print("PASS  sliding windows preserve order, hide future and cap Han context")
    from general.scale import epoch_chunks
    # The whole first pass must not drop rare rows. Column zero distinguishes
    # the extra rows from a second copy of a common training item.
    extra = data[:3].copy()
    extra[:, 1, 0] = 0
    blocks = {"phrases": extra[:1], "words": extra[1:]}
    broad = np.concatenate(list(epoch_chunks(data, blocks, w, rng, 1, 0)))
    assert len(broad) == len(data) + len(extra)
    assert np.count_nonzero(broad[:, 1, 0] == 0) == len(extra)
    assert np.all((broad[:, 1] >= 0).sum(axis=1) == 4)
    second = np.concatenate(list(epoch_chunks(data, blocks, w, rng, 1, 1)))
    assert len(second) == len(data) + 3
    assert np.any((second == extra[0]).all(axis=(1, 2)))
    half = w.sliding(extra[:1], rng, 1, whole=True, half_rate=1)
    assert np.any((second == half[0]).all(axis=(1, 2)))
    print("PASS  full coverage plus uncut phrase pairs after rebalancing")


if __name__ == "__main__":
    main()
