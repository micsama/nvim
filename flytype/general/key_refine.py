"""Parallel correction from a frozen first pass, soft alternatives and word evidence."""
import argparse
import json
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torch.nn.utils.rnn import pad_sequence
from safetensors.torch import load_file

from general.check_denoise import load_model, paths
from general.key_actions import OUT, START
from general.key_prior import WordEvidence


class Correction(nn.Module):
    def __init__(self, base, width=192, *, lexicon=True):
        super().__init__()
        d = base.symbols.embedding_dim
        self.input = nn.Linear(2*d+4, width)
        self.layers = nn.ModuleList(nn.TransformerEncoderLayer(
            width, 4, 3*width, dropout=.1, batch_first=True, norm_first=True)
            for _ in range(2))
        self.norm = nn.LayerNorm(width)
        self.delta = nn.Linear(width, d)
        nn.init.zeros_(self.delta.weight)
        nn.init.zeros_(self.delta.bias)
        self.words = WordEvidence(base.abc, width) if lexicon else None

    def forward(self, base, ids, active, code, hits, *, words=True, with_hidden=False):
        # Always train on the model's own uncertain predictions, never the target.
        hidden = base.encode(ids, torch.zeros_like(ids), ids.new_ones((len(ids), 1)).float())
        logits = base.scores(hidden, code)
        prob, slots = logits.softmax(-1).topk(4)
        tokens = base.legal[code].gather(-1, slots).clamp_min(0)
        tokens = torch.where(slots == 0, ids.unsqueeze(-1), tokens)
        soft = (base.symbols(tokens)*prob.unsqueeze(-1)).sum(-2)
        hints = torch.cat((soft, prob), -1) * active.unsqueeze(-1)
        h = self.input(torch.cat((hidden, hints), -1))
        for layer in self.layers:
            h = layer(h, src_key_padding_mask=ids.eq(0))
        h = self.norm(h)
        # Score the full legal alphabet. The four hypotheses only supply features.
        scores = base.scores(hidden + self.delta(h), code)
        if words:
            # For a Han pair, its previous start is two keys back. At the very
            # first key use the last committed symbol before the START marker.
            first = F.pad(ids[:, :-1], (1, 0)).eq(START)
            prev = F.pad(torch.where(active, tokens[..., 0], ids), (2, 0))[:, :-2]
            prev = torch.where(first | F.pad(active, (2, 0))[:, :-2], prev, 0)
            # WordEvidence numbers COPY then Han slots. CONT has its own score.
            lexical = self.words(h, torch.cat((scores[..., :1], scores[..., 2:]), -1),
                                 prev, code, self.words.following(ids), hits)
            scores = torch.cat((lexical[..., :1], scores[..., 1:2], lexical[..., 1:]), -1)
        return (scores, hidden) if with_hidden else scores


class Refiner(nn.Module):
    def __init__(self, size):
        super().__init__()
        self.base = load_model(size).requires_grad_(False)
        self.abc = self.base.abc
        self.head = Correction(self.base)

    def train(self, mode=True):
        super().train(mode)
        self.base.eval()
        return self

    def layout(self, ids):
        return self.base.layout(ids)

    def forward(self, batch):
        ids, active, code, truth = self.base.targets(batch[:, :5])
        scores = self.head(self.base, ids, active, code, batch[:, 5].long())
        return F.cross_entropy(scores.flatten(0, 1), truth.masked_fill(~active, -100).flatten())

    @torch.no_grad()
    def search(self, queries, *, words=True, with_scores=False):
        sequences, hits = [], []
        for left, raw in queries:
            seq = self.abc.input(left, raw)
            sequences.append(torch.tensor(seq))
            freq = self.head.words.lex.english(raw)
            hits.append(torch.tensor([0]*(len(seq)-len(raw)) + freq))
        ids = pad_sequence(sequences, batch_first=True)
        active, code = self.layout(ids)
        scores = self.head(self.base, ids, active, code, pad_sequence(hits, batch_first=True),
                           words=words).log_softmax(-1)
        results = []
        for i, (_, raw) in enumerate(queries):
            logp = scores[i, active[i]]
            ranked = paths(self.abc, raw, logp)
            results.append((ranked, logp) if with_scores else ranked)
        return results


def load_refiner(size):
    model = Refiner(size)
    model.head.load_state_dict(load_file(OUT / ("refine-"+size) / "model.safetensors"))
    return model.eval()


if __name__ == "__main__":
    from general.check_keys import probe_groups
    from collections import Counter
    parser = argparse.ArgumentParser()
    parser.add_argument("size")
    parser.add_argument("--bench", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    model = load_refiner(args.size)
    if args.bench:
        times = []
        for _, cases in probe_groups(6):
            for row in cases:
                raw = row["raw"].lower()
                for end in range(1, 1 + min(len(raw), 32)):
                    start = time.perf_counter()
                    model.search([("", raw[:end])])
                    times.append((time.perf_counter()-start)*1000)
        print("P50/P95 ms", np.percentile(times[10:], [50, 95]).round(2).tolist())
    else:
        for (group, mode), cases in probe_groups():
            stats = Counter()
            for i in range(0, len(cases), 32):
                rows = cases[i:i+32]
                results = model.search([("", row["raw"].lower()) for row in rows])
                for row, ranked in zip(rows, results, strict=True):
                    gold = {s.lower() for s in row["targets"]}
                    stats.update(n=1, top1=int(ranked[0][1] in gold),
                                 top3=int(any(p[1] in gold for p in ranked)),
                                 boundary=int(ranked[0][2] == row["mask"]))
            print(group, mode, json.dumps(stats), flush=True)
