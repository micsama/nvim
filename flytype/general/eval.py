"""Frozen full-code evaluation; only aggregate counts leave the local corpus folder."""

import json
import numpy as np
from safetensors.numpy import load_file
from general.dataset import ROOT


def hidden(w, dilation, ids):
    h = w["embed.weight"][ids] * 8
    for i, d in enumerate(dilation):
        padded = np.pad(h, ((d, d), (0, 0)))
        x = np.concatenate([padded[: -2 * d], h, padded[2 * d :]], axis=1)
        z = h + np.maximum(0, x @ w[f"mix.{i}.weight"].T + w[f"mix.{i}.bias"])
        centered = z - z.mean(axis=-1, keepdims=True)
        h = (
            centered
            / np.sqrt((centered**2).mean(axis=-1, keepdims=True) + 1e-5)
            * w[f"norm.{i}.weight"]
            + w[f"norm.{i}.bias"]
        )
    return h


def transformer(w, h, cfg):
    heads = cfg["heads"]
    n,d = h.shape
    def norm(x,key):
        z = x-x.mean(-1,keepdims=True)
        return z/np.sqrt((z*z).mean(-1,keepdims=True)+1e-5)*w[key+".weight"]+w[key+".bias"]
    def attend(q,k,v):
        scores = q @ k.swapaxes(-1,-2) / np.sqrt(np.float32(d//heads))
        weights = np.exp(scores-scores.max(-1,keepdims=True))
        return ((weights/weights.sum(-1,keepdims=True)) @ v).transpose(1,0,2).reshape(n,d)
    for i in range(cfg["layers"]):
        prefix = f"blocks.layers.{i}."
        x = norm(h,prefix+"ln1")
        projections = [(x @ w[prefix+"attention."+k+"_proj.weight"].T)
                       .reshape(n,heads,d//heads).transpose(1,0,2) for k in ("query","key","value")]
        h += attend(*projections) @ w[prefix+"attention.out_proj.weight"].T
        x = norm(h,prefix+"ln2")
        x = np.maximum(0,x @ w[prefix+"linear1.weight"].T+w[prefix+"linear1.bias"])
        h += x @ w[prefix+"linear2.weight"].T+w[prefix+"linear2.bias"]
    return norm(h,"blocks.ln")


class Predictor:
    def __init__(self, name):
        folder = ROOT / "checkpoints" / name
        self.cfg = json.loads((folder / "config.json").read_text())
        self.w = {
            k: v.astype(np.float32)
            for k, v in load_file(folder / "encoder.safetensors").items()
        }
        self.code = {}
        offset = 0
        for i, (k, chars) in enumerate(self.cfg["table"].items()):
            self.code[k] = (i, chars, slice(offset, offset + len(chars)))
            offset += len(chars)
        assert self.w["head.weight"].shape == (offset, self.cfg["width"])

        self.context = {}
        if "initials" in self.cfg:
            for key in self.cfg["initials"]:
                buckets = [
                    v for k, v in self.code.items() if len(k) == 2 and k.startswith(key)
                ]
                self.code[key] = (
                    len(self.code),
                    "".join(v[1] for v in buckets),
                    slice(buckets[0][2].start, buckets[-1][2].stop),
                )
            self.context = {
                c: i + len(self.code) for i, c in enumerate(self.cfg["context_chars"])
            }

    def scores(self, keys, left=""):
        return self.features(keys,left)[0]

    def features(self, keys, left=""):
        parts = [self.code.get(keys[i : i + 2]) for i in range(0, len(keys), 2)]
        if None in parts or not parts:
            return [], None
        w = self.w
        prefix = []
        for ch in reversed(left[-sum(self.cfg["dilation"]) :]):
            if ch not in self.context:
                break
            prefix.append(self.context[ch])
        h = hidden(w, self.cfg["dilation"], prefix[::-1] + [p[0] for p in parts])
        if "transformer" in self.cfg:
            y = transformer(w,h @ w["up.weight"].T+w["up.bias"],self.cfg["transformer"])
            h += y @ w["down.weight"].T+w["down.bias"]
        return [
            (chars, w["head.weight"][sl] @ x + w["head.bias"][sl])
            for x, (_, chars, sl) in zip(h[len(prefix) :], parts)
        ], h[len(prefix):]


def direct(scores, limit=9):
    """Exact k-best for additive position scores. No seed, word list or reranker."""
    if not scores or limit < 1:
        return []
    texts, totals = [""], np.zeros(1)
    for chars, logits in scores:
        if len(chars) != len(set(chars)):
            # A polyphone can occur more than once under an initial.
            best = {}
            for c, v in zip(chars, logits):
                best[c] = max(best.get(c, -np.inf), v)
            chars, logits = "".join(best), np.array(list(best.values()))
        scores2 = totals[:, None] + logits[None, :]
        ids = np.argsort(-scores2.ravel(), kind="stable")[:limit]
        texts = [texts[i // len(chars)] + chars[i % len(chars)] for i in ids]
        totals = scores2.ravel()[ids]
    return texts
