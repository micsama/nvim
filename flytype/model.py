"""Bidirectional key encoder. No causal mask, autoregressive loop or word dictionary."""

import json
import math
from pathlib import Path
import mlx.core as mx
import mlx.nn as nn
from mlx.utils import tree_flatten
from dataset import FIRST_HAN, VOCAB


class Block(nn.Module):
    def __init__(self, d):
        super().__init__()
        self.norm1 = nn.LayerNorm(d)
        self.qkv = nn.Linear(d, 3 * d, bias=False)
        self.proj = nn.Linear(d, d, bias=False)
        self.norm2 = nn.LayerNorm(d)
        self.up = nn.Linear(d, 4 * d)
        self.down = nn.Linear(4 * d, d)

    def __call__(self, x, mask):
        b, t, d = x.shape
        q, k, v = (
            self.qkv(self.norm1(x))
            .reshape(b, t, 3, d // 64, 64)
            .transpose(2, 0, 3, 1, 4)
        )
        a = mx.fast.scaled_dot_product_attention(q, k, v, scale=1 / 8, mask=mask)
        x = x + self.proj(a.transpose(0, 2, 1, 3).reshape(b, t, d))
        return x + self.down(nn.gelu_approx(self.up(self.norm2(x))))


class FlyType(nn.Module):
    def __init__(self, width, layers, bigrams=True):
        super().__init__()
        self.tokens = nn.Embedding(VOCAB, width)
        self.position = nn.Embedding(128, width)
        if bigrams:
            self.pair = nn.Embedding(677, width)
        self.blocks = [Block(width) for _ in range(layers)]
        self.norm = nn.LayerNorm(width)
        self.action = nn.Linear(width, 3)

    def encode(self, ids, pairs, pos, padded=True):
        x = self.tokens(ids) + self.position(pos)
        if hasattr(self, "pair"):
            x = x + self.pair(pairs)
        x = x * math.sqrt(x.shape[-1])
        mask = (ids != 0)[:, None, None, :] if padded else None
        for block in self.blocks:
            x = block(x, mask)
        x = self.norm(x)
        return x, self.action(x)

    def han(self, x):
        if isinstance(self.tokens, nn.QuantizedEmbedding):
            return self.tokens.as_linear(x)[..., FIRST_HAN:]
        return x @ self.tokens.weight[FIRST_HAN:].T

    def __call__(self, ids, pairs, pos):
        x, actions = self.encode(ids, pairs, pos)
        return actions.argmax(-1), self.han(x).argmax(-1) + FIRST_HAN

    def num_params(self):
        return sum(p.size for _, p in tree_flatten(self.parameters()))


def quantize(net, bits):
    # Keep tiny, sensitive layers in half precision.
    nn.quantize(
        net,
        group_size=64,
        bits=bits,
        class_predicate=lambda name, m: (
            name == "tokens" or (isinstance(m, nn.Linear) and name != "action")
        ),
    )


def load(folder, dtype=mx.float16, bits=16):
    folder = Path(folder)
    cfg = json.loads((folder / "config.json").read_text())
    chars = json.loads((folder / "tokenizer.json").read_text())
    model = FlyType(**cfg)
    if bits == 16:
        model.load_weights(str(folder / "model.safetensors"))
        model.set_dtype(dtype)
    else:
        model.set_dtype(dtype)
        quantize(model, bits)
        model.load_weights(str(folder / f"model.q{bits}.safetensors"))
    model.eval()
    mx.eval(model.parameters())
    return model, chars
