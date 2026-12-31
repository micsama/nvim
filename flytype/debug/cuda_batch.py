"""Throughput vs. batch size at fixed examples, without touching checkpoints."""
import argparse
import json
import time

import numpy as np
import torch

from training.model import train_w2 as w2


def active_keys(model, batch):
    """Keep all context in attention, but only project positions with a label."""
    ids, pos, _, code, label = batch.unbind(1)
    hidden = model.keys.encode(ids, torch.zeros_like(ids), ids.new_ones((len(ids), 1)))
    row, step = label.ge(0).nonzero(as_tuple=True)
    allowed = model.allowed[code[row, step]]
    scores = model.keys.out(hidden[row, pos[row, step]])
    scores = scores.gather(1, allowed.clamp_min(0)).float().masked_fill(allowed < 0, -1e6)
    return torch.nn.functional.cross_entropy(scores, label[row, step])


def measure(model, objective, array, passes, sizes):
    # Every case replays the same complete windows. The last dimension includes
    # BOS and padding. The benchmark measures the entire update, including H2D.
    order = np.random.default_rng(w2.SEED).permutation(len(array))
    count = sizes[-1] * passes
    if len(order) < count:
        raise ValueError("not enough examples for the requested number of passes")
    indices = order[:count]
    optimizer = torch.optim.AdamW(model.parameters(), lr=0., fused=True)

    def step(idx):
        batch = torch.from_numpy(array[idx]).to("cuda", non_blocking=True).long()
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            loss = objective(model, batch)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
        optimizer.step()
        return loss

    for size in sizes:
        for _ in range(5):
            step(indices[:size])
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        start = time.monotonic()
        for idx in indices.reshape(-1, size):
            loss = step(idx)
        torch.cuda.synchronize()
        seconds = time.monotonic()-start
        if not torch.isfinite(loss):
            raise ValueError("non-finite loss")
        print(json.dumps(dict(objective=objective.__name__, batch=size, length=array.shape[-1], windows=count,
                              seconds=round(seconds, 4), windows_s=round(count/seconds),
                              peak_mib=round(torch.cuda.max_memory_allocated()/2**20))), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("keys", "history"))
    cli.add_argument("--passes", type=int, default=16)
    args = cli.parse_args()
    torch.set_num_threads(1)
    torch.manual_seed(w2.SEED)
    if args.stage == "keys":
        net, fn = w2.key_model(), w2.key_loss
        data = np.load(w2.OUT/"train-17.npy", mmap_mode="r")
        batch_size = 8192 // 17
    else:
        net, fn = w2.language_model(), w2.language_loss
        data = np.load(w2.OUT/"causal-data/train-0-14.npy", mmap_mode="r")
        batch_size = 12288 // data.shape[-1]
    sizes = [batch_size*m for m in (1, 2, 4)]
    measure(net, fn, data, args.passes, sizes)
    if args.stage == "keys":
        batch = torch.from_numpy(data[:128].copy()).long().cuda()
        # Disable dropout for a direct check of the two objectives.
        net.eval()
        with torch.no_grad():
            torch.testing.assert_close(fn(net, batch), active_keys(net, batch))
        net.train()
        measure(net, active_keys, data, args.passes, sizes)
