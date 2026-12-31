"""PyTorch/CUDA training for W2. Use the same action table and schedule as MLX."""
import argparse
import copy
import json
import math
import time

import numpy as np
import torch
from safetensors.torch import load_file, save_file
from torch import nn
from torch.nn import functional as F

from training.model.encoder import Denoiser
from training.model.transduce import PhraseEvidence, Transducer
from training.model.key_actions import Alphabet, OUT, RUN, paired_rows
from training.model.w2_data import base_rows, focused_rows, evidence_data, domain_rows, word_ends

SEED = 206
ABC = Alphabet(json.loads((OUT / "table.json").read_text()))


def train(stage, model, rows, objective, rates, *, epochs=1, tokens=6144,
          warmup=100, decay=.01):
    rng = np.random.default_rng(SEED)
    sizes = [min(2048, tokens // row.shape[-1]) for row in rows]
    steps = sum(math.ceil(len(row)/n) for row, n in zip(rows, sizes))
    total = steps * epochs
    print(stage, "windows/epoch", sum(map(len, rows)), "steps", total, flush=True)
    groups = [{"params": list(getattr(model, k).parameters()), "lr": lr} for k, lr in rates.items()]
    opt = torch.optim.AdamW(groups, betas=(.9, .999), weight_decay=decay, fused=True)
    torch.cuda.reset_peak_memory_stats()
    torch.cuda.synchronize()
    start = time.monotonic()
    step = 0
    for epoch in range(epochs):
        batches = []
        for row, size in zip(rows, sizes):
            order = rng.permutation(len(row))
            batches.extend((row, order[i:i+size]) for i in range(0, len(row), size))
        rng.shuffle(batches)
        running = torch.zeros((), device="cuda")
        for row, idx in batches:
            step += 1
            scale = min(step/warmup, 1.) * (.55 + .45*math.cos(math.pi*step/total))
            for group, lr in zip(opt.param_groups, rates.values()):
                group["lr"] = lr * scale
            batch = torch.from_numpy(row[idx]).to("cuda", non_blocking=True).long()
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                loss = objective(model, batch)
            loss.backward()
            norm = nn.utils.clip_grad_norm_(model.parameters(), 1.)
            opt.step()
            running += loss.detach()
            if step in (1, 10, 50) or step % 200 == 0 or step == total:
                if not torch.isfinite(running):
                    raise ValueError("non-finite loss")
                print(stage, step, total, round(loss.item(), 5), round(norm.item(), 3),
                      round(time.monotonic()-start, 2), round(torch.cuda.max_memory_allocated()/1e9, 2),
                      flush=True)
        dest = RUN / stage
        dest.mkdir(parents=True, exist_ok=True)
        meta = dict(stage=stage, epoch=epoch+1, seed=SEED, steps=step, tokens=tokens,
                    mean_loss=running.item()/steps, seconds=time.monotonic()-start,
                    device=torch.cuda.get_device_name(), torch=torch.__version__)
        save_file(model.state_dict(), dest/"next.safetensors")
        (dest/"next.safetensors").replace(dest/"model.safetensors")
        (dest/"training.json").write_text(json.dumps(meta, indent=2))


def keyboard():
    keys = Denoiser(ABC, "large")
    nn.init.normal_(keys.symbols.weight, std=.15)
    nn.init.normal_(keys.pos.weight, std=.04)
    for layer in keys.layers:
        layer.self_attn.dropout = 0.
    for name, p in keys.named_parameters():
        if name.startswith("noise.") or name.endswith("bias"):
            nn.init.zeros_(p)
        elif p.ndim == 2 and not name.startswith(("symbols.", "pos.")):
            nn.init.normal_(p, std=p.shape[1]**-.5)
    return keys


def key_scores(model, batch):
    keys = model.keys
    ids, pos, _, codes = batch[:, :4].unbind(1)
    x = keys.encode(ids, torch.zeros_like(ids), ids.new_ones((len(ids), 1)))
    hidden = x[torch.arange(len(ids), device=ids.device)[:, None], pos]
    allowed = model.allowed[codes]
    logits = keys.out(hidden).gather(-1, allowed.clamp_min(0))
    return logits.float().masked_fill(allowed < 0, -1e6)


def key_loss(model, batch):
    return F.cross_entropy(key_scores(model, batch).flatten(0, 1), batch[:, 4].flatten())


def key_model():
    model = nn.Module()
    model.keys = keyboard()
    model.register_buffer("allowed", torch.from_numpy(ABC.legal()), persistent=False)
    return model.cuda()


def train_keys():
    train("keys", key_model(), base_rows(), key_loss, {"keys": .00065}, tokens=8192, warmup=200)


def init_weights(layer):
    if isinstance(layer, nn.Linear):
        nn.init.normal_(layer.weight, std=layer.in_features**-.5)
        if layer.bias is not None:
            nn.init.zeros_(layer.bias)


def language_model():
    from training.model.causal import History
    model = nn.Module()
    model.history = History(len(ABC.tokens), width=384, layers=6)
    model.apply(init_weights)
    nn.init.normal_(model.history.embed.weight, std=.2)
    nn.init.normal_(model.history.position.weight, std=.025)
    return model.cuda()


def language_loss(model, batch, weights=None):
    h, _ = model.history(batch[:, :-1])
    logits = model.history.out(h)
    target = batch[:, 1:]
    ce = F.cross_entropy(logits.flatten(0, 1), target.flatten(), ignore_index=0, reduction="none")
    valid = target.ne(0)
    if weights is not None:
        valid = valid * weights[:, None]
    return (ce.view_as(target)*valid).sum() / valid.sum()


def train_history(lccc=False):
    from training.model.w2_data import language_rows
    model = language_model()
    if lccc:
        model.load_state_dict(checkpoint("history"))
    # Match probe_mlx: six-layer probes use beta2=.999, unlike the older mac-lm.
    train("history-lccc" if lccc else "history", model, language_rows(ABC, lccc),
          language_loss, {"history": .00055 if lccc else .0012},
          epochs=1 if lccc else 2, tokens=12288, warmup=180)


def checkpoint(name):
    return load_file(RUN / name / "model.safetensors")


def train_domains(daily=False):
    model = language_model()
    model.load_state_dict(checkpoint("domains" if daily else "history-lccc"))
    rows, weights, rate = domain_rows("everyday" if daily else "domains-v2")
    weights = torch.from_numpy(weights).cuda()

    def weighted_loss(net, batch):
        return language_loss(net, batch[:, 1:], weights[batch[:, 0]])

    train("everyday" if daily else "domains", model, rows, weighted_loss,
          {"history": rate}, tokens=12288, warmup=120)


def distill(scores, truth, labels, temp, hard):
    # Use finite log probabilities on masked slots to avoid 0 * -inf.
    logp = F.log_softmax(scores/temp, dim=-1).clamp_min(-1e6)
    soft = -(F.softmax(truth/temp, dim=-1)*logp).sum(-1)
    ce = F.cross_entropy(scores.flatten(0, 1), labels.flatten())
    return hard*ce + (1-hard)*temp**2*(soft*labels.ge(0)).sum()/labels.ge(0).sum()


def train_switch():
    # Use the original clean windows for both stages, before adding whole words.
    rows = focused_rows(OUT / "runs/clean-switch")
    teacher = key_model()
    teacher.load_state_dict(checkpoint("keys"))
    train("switch", teacher, rows, key_loss, {"keys": .00018}, tokens=8192)
    teacher.eval().requires_grad_(False)
    student = copy.deepcopy(teacher).requires_grad_(True)
    student.keys.layers = nn.ModuleList(student.keys.layers[i] for i in (0, 2, 5, 7))

    def loss(model, batch):
        return distill(key_scores(model, batch), key_scores(teacher, batch),
                       batch[:, 4], 2., .25)

    train("student", student, rows, loss, {"keys": .00012}, tokens=8192)


def transducer(english=False, phrases=False):
    model = Transducer(english=english, phrases=phrases, key_layers=4, width=384, blocks=6)
    for layer in model.keys.layers:
        layer.self_attn.dropout = 0.
    return model


def action_loss(model, batch):
    return model(batch)


def train_joint():
    model = transducer()
    model.fuse[0].apply(init_weights)
    state = {**checkpoint("student"), **checkpoint("everyday")}
    state.update({"fuse."+k: v for k, v in model.fuse.state_dict().items()})
    model.load_state_dict(state)
    rows = list(paired_rows(ABC, focused_rows()+base_rows()))
    train("joint", model.cuda(), rows, action_loss,
          {"keys": .000095, "history": .00014, "fuse": .001})


def train_phrases():
    rows, english, phrases = evidence_data()
    model = transducer(english=True)
    model.entries = torch.from_numpy(english)
    model.load_state_dict({**checkpoint("joint"), "english.weight": model.english.weight})
    train("english", model.cuda(), rows, action_loss,
          {"keys": .000016, "history": .000025, "fuse": .0001, "english": .003})
    model.phrases = PhraseEvidence(384)
    model.phrases.query.apply(init_weights)
    model.phrases.score[0].apply(init_weights)
    model.phrases.entries = torch.from_numpy(phrases)
    train("phrases", model.cuda(), rows, action_loss,
          {"keys": .000003, "history": .000005, "fuse": .000025, "english": .0001, "phrases": .008})


def int4_weights(model):
    # Straight-through derivative with exactly the exporter's FP16 block scale.
    weights = {}
    for name, p in model.named_parameters():
        if p.ndim != 2 or p.numel() < 65536 or p.shape[1] % 64:
            continue
        block = p.detach().reshape(-1, 64)
        scale = (block.abs().amax(dim=-1, keepdim=True)/7).half().float()
        scale.masked_fill_(scale == 0, 1.)
        rounded = (block/scale).round().clamp_(-7, 7)*scale
        weights[name] = (p-p.detach()) + rounded.view_as(p)
    return weights


def train_qat():
    rows, english, phrases = evidence_data()
    model = transducer(english=True, phrases=True)
    model.load_state_dict(checkpoint("phrases"))
    model.entries = torch.from_numpy(english)
    model.phrases.entries = torch.from_numpy(phrases)
    model.eval().cuda()
    teacher = copy.deepcopy(model).requires_grad_(False)

    def loss(net, batch):
        target = teacher(batch, logits=True)
        scores = torch.func.functional_call(net, int4_weights(net), (batch,), {"logits": True})
        return distill(scores, target, batch[:, 4], 1.5, .2)

    train("qat", model, rows, loss, {k: .000015 for k in ("keys", "history", "fuse", "english", "phrases")},
          warmup=40, decay=0.)


class Boundary(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.w = nn.Parameter(torch.randn(64, width*2)/(width*2)**.5)
        self.b = nn.Parameter(torch.zeros(64))
        self.v = nn.Parameter(torch.zeros(64))

    def forward(self, features):
        return F.silu(F.linear(features, self.w, self.b)) @ self.v


def train_boundary():
    base = transducer(english=True, phrases=True)
    base.load_state_dict(checkpoint("qat"))
    base.eval().requires_grad_(False)
    lm = copy.deepcopy(base.history).cuda()
    lm.load_state_dict(int4_weights(lm), strict=False)
    base.boundary = Boundary(lm.embed.embedding_dim)

    def loss(net, batch):
        ids, labels = batch[:, 0], batch[:, 1, 1:]
        h, _ = lm(ids[:, :-1])
        tokens = lm.embed(ids[:, 1:]) * 5
        with torch.autocast("cuda", enabled=False):
            logits = net.boundary(torch.cat((h, tokens), -1).float())
            ce = F.binary_cross_entropy_with_logits(logits, labels.eq(2).float(), reduction="none")
        return (ce * labels.gt(0)).sum()/labels.gt(0).sum()

    train("transduce-phrases-w2-cuda-qat", base.cuda(), word_ends(ABC, SEED), loss,
          {"boundary": .003}, tokens=12288, warmup=60)


if __name__ == "__main__":
    stages = {"keys": train_keys, "history": train_history, "lccc": lambda: train_history(True),
              "domains": train_domains, "everyday": lambda: train_domains(True),
              "switch": train_switch, "joint": train_joint, "phrases": train_phrases,
              "qat": train_qat, "boundary": train_boundary}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", nargs="+", choices=stages)
    args = parser.parse_args()
    if RUN == OUT:
        parser.error("set FLYTYPE_RUN=w2 (or a separate run with W2 switch-data)")
    torch.set_num_threads(1)
    for name in args.stages:
        torch.manual_seed(SEED)
        stages[name]()
        torch.cuda.empty_cache()
