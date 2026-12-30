"""Numerical checks for the continuation experiment. Run with MLX."""
from itertools import product
import json
import numpy as np
import mlx.core as mx

from general.fit import BASE, encoder, chain_loss, windows, batches
from general.lccc import encode, align


def check_chain():
    rng = np.random.default_rng(17)
    u = rng.normal(size=(3, 5, 3)).astype(np.float32)
    e = rng.normal(size=(3, 4, 3, 3)).astype(np.float32)
    mask = np.array([[0, 1, 1, 1, 0], [1, 1, 0, 0, 0], [0, 0, 0, 0, 1]], bool)
    total = 0.
    for b, m in enumerate(mask):
        positions = np.flatnonzero(m)
        paths = []
        for path in product(range(3), repeat=len(positions)):
            value = sum(u[b, i, c] for i, c in zip(positions, path))
            value += sum(e[b, i, a, c] for i, a, c in zip(positions, path, path[1:]))
            paths.append(value)
        total += np.logaddexp.reduce(paths) - paths[0]
    value, (du, de) = mx.value_and_grad(chain_loss, argnums=(0, 1))(mx.array(u), mx.array(e), mx.array(mask))
    np.testing.assert_allclose(value.item(), total / mask.sum(), atol=1e-6)
    assert not np.array(du)[~mask].any()
    assert not np.array(de)[~(mask[:, :-1] & mask[:, 1:])].any()
    assert np.linalg.norm(np.array(du)) > 0 and np.linalg.norm(np.array(de)) > 0
    print("PASS exhaustive path likelihood, masked prefix and padding, nonzero gradients")


def check_inputs():
    cfg = json.loads((BASE/"config.json").read_text())
    w = windows(cfg)
    lookup = w.lattice_choices()
    rows = encode(align(["今天我们", "技术文档", "他想写代码"] * 40))
    for b in batches(rows, np.arange(len(rows)), w):
        x, y = b[:, 0], b[:, 1]
        live = y >= 0
        codes = np.where(live, x, 0)
        ids = lookup[codes, y]
        assert (ids[live] >= 0).all()
        np.testing.assert_array_equal(ids[0::2], ids[1::2])
    x = mx.array(rows[:3, 0].astype(np.int32))
    a = encoder(cfg, False)(x)
    b = encoder(cfg, True)(x)
    np.testing.assert_allclose(np.array(a), np.array(b), atol=1e-5)
    print("PASS full/partial gold IDs, logits identical before deepening")


if __name__ == "__main__":
    check_chain()
    check_inputs()
