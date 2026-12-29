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


if __name__ == "__main__":
    main()
