"""Character-only causal control. No keyboard or lexicon features during training."""

import json
import re
import time
import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
from mlx.utils import tree_flatten
import numpy as np
from dataset import ROOT, read_rows
from model import Block

FOLDER = ROOT / "checkpoints" / "char-lm"
T = 40


class CharLM(nn.Module):
    def __init__(self, size, width=128, layers=3):
        super().__init__()
        self.embedding = nn.Embedding(size, width)
        self.position = nn.Embedding(T, width)
        self.blocks = [Block(width) for _ in range(layers)]
        self.norm = nn.LayerNorm(width)
        self.head = nn.Linear(width, size)

    def __call__(self, ids, last=False):
        t = ids.shape[1]
        x = (self.embedding(ids) + self.position(mx.arange(t))) * 8
        for block in self.blocks:
            x = block(x, "causal")
        return self.head(self.norm(x[:, -1] if last else x))


def load():
    vocab = json.loads((FOLDER / "tokenizer.json").read_text())
    net = CharLM(len(vocab))
    net.load_weights(str(FOLDER / "char.safetensors"))
    net.eval()
    mx.eval(net.parameters())
    return net, vocab


def train():
    mx.random.seed(17)
    rng = np.random.default_rng(17)
    groups = read_rows(ROOT / "data/examples.jsonl")

    def runs(split):
        return [
            t for row in groups[split] for t in re.findall("[一-鿿]+", row["target"])
        ]

    train = runs("train")
    vocab = ["<pad>", "<bos>", "<unk>"] + sorted(set("".join(train)))
    lookup = {c: i for i, c in enumerate(vocab)}

    def matrix(texts):
        a = np.zeros((len(texts), T + 1), dtype=np.int32)
        for i, s in enumerate(texts):
            a[i, : len(s) + 1] = [1] + [lookup.get(c, 2) for c in s]
        return a

    x, d = matrix(train), matrix(runs("dev"))
    net = CharLM(len(vocab))
    opt = optim.AdamW(learning_rate=0.001)

    def loss(net, b):
        y = b[:, 1:]
        valid = y >= 3
        ce = nn.losses.cross_entropy(net(b[:, :-1]), y)
        return (ce * valid).sum() / valid.sum()

    grad = nn.value_and_grad(net, loss)
    FOLDER.mkdir(exist_ok=True, parents=True)
    best = float("inf")
    history = []
    start = time.perf_counter()
    for epoch in range(10):
        rng.shuffle(x)
        for i in range(0, len(x), 64):
            val, g = grad(net, mx.array(x[i : i + 64]))
            g, _ = optim.clip_grad_norm(g, 1)
            opt.update(net, g)
            mx.eval(net.parameters(), opt.state, val)
        dev = loss(net, mx.array(d)).item()
        history.append(dev)
        print(epoch + 1, dev, flush=True)
        if dev < best:
            best = dev
            net.save_weights(str(FOLDER / "char.safetensors"))
            (FOLDER / "tokenizer.json").write_text(
                json.dumps(vocab, ensure_ascii=False)
            )
    meta = dict(
        train_runs=len(x),
        characters=len(vocab) - 3,
        params=sum(p.size for _, p in tree_flatten(net.parameters())),
        seconds=time.perf_counter() - start,
        dev_nll=history,
        best_epoch=history.index(best) + 1,
    )
    (FOLDER / "training.json").write_text(json.dumps(meta, indent=2))
    print(meta)
    restored, _ = load()
    assert abs(loss(restored, mx.array(d)).item() - best) < 1e-4
    a, b = mx.array([[1, 4, 5, 6], [1, 4, 3, 3]]), mx.array([[1, 4]])
    assert mx.allclose(restored(a)[:, :2, :], restored(b), atol=1e-4).item()


if __name__ == "__main__":
    train()
