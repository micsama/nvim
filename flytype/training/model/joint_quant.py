"""Shared format for native W4/W8 blocks and the CUDA comparison. One FP16 scale per 64 weights."""
import numpy as np


def packed(w, bits):
    if bits not in (4, 8, 32):
        raise ValueError(bits)
    if bits == 32 or w.ndim != 2 or w.size < 65536 or w.shape[1] % 64:
        return w
    levels = (1 << (bits-1))-1
    blocks = w.reshape(-1, 64)
    scale = (np.abs(blocks).max(axis=1, keepdims=True)/levels).astype("<f2")
    scale[scale == 0] = 1
    codes = np.rint(blocks / scale).clip(-levels, levels).astype(np.int8)
    if bits == 4:
        # Each vector load yields two consecutive runs of signed weights.
        codes = (codes[:, :32] & 15) | (codes[:, 32:] << 4)
    return np.concatenate((scale.view(np.uint8), codes.view(np.uint8)), axis=1)


def restored(w, bits):
    data = packed(w, bits)
    if data is w:
        return w
    scale = data[:, :2].view("<f2")
    codes = data[:, 2:].view(np.int8)
    if bits == 4:
        codes = np.concatenate(((codes << 4) >> 4, codes >> 4), axis=1)
    return (codes.astype(np.float32) * scale).reshape(w.shape)


def compare():
    import json
    from collections import Counter, defaultdict
    import torch
    from training.eval.check_transduce import load, samples, search
    torch.set_num_threads(1)
    net = load("transduce-phrases", lccc=True)
    original = {k:v.detach().numpy().copy() for k,v in net.named_parameters()}
    net.cuda()
    rows = sorted(samples(net, "joint-dev"), key=lambda r:len(r[2]))
    stats = defaultdict(Counter)
    for bits in (8,4):
        with torch.no_grad():
            for k, param in net.named_parameters():
                param.copy_(torch.from_numpy(restored(original[k], bits)))
        results = []
        for i in range(0,len(rows),192):
            if i%9600 == 0:
                print(bits, i, "/", len(rows), flush=True)
            batch = rows[i:i+192]
            results.extend(search(net, [(l,r) for _,l,r,_ in batch], 4))
        if bits == 8:
            reference = results
    for (group, _, _, gold), a, b in zip(rows, reference, results, strict=True):
        x, y = a[0] in gold, b[0] in gold
        for tag in ("all",group):
            stats[tag].update(n=1, first8=int(x), first4=int(y),
                              three8=int(not gold.isdisjoint(a[:3])), three4=int(not gold.isdisjoint(b[:3])),
                              changed=int(a[0]!=b[0]), gain=int(y and not x), lost=int(x and not y))
    for tag, counts in sorted(stats.items()):
        print(tag, json.dumps(counts), flush=True)


if __name__ == "__main__":
    compare()
