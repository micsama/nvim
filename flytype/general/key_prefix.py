"""Score all prefixes of the first complete path without running the encoder again."""
import argparse
from hashlib import sha256
import json
import math

import numpy as np
import torch
from torch.nn import functional as F

from general.key_actions import OUT, ROOT
from general.key_refine import load_refiner

FILE = OUT / "refine-large/prefix.json"


def conditional(best, scores):
    """P(next chosen arc | path so far, raw), summed over every legal completion."""
    lp = scores.double().numpy()
    # A copied key consumes one slot. A Han syllable also needs its continuation
    # score unless it is the final half syllable.
    han = np.logaddexp.reduce(lp[:, 2:], axis=1)
    han[:-1] += lp[1:, 1]
    suffix = np.zeros(len(lp)+2)
    for i in reversed(range(len(lp))):
        suffix[i] = np.logaddexp(lp[i, 0] + suffix[i+1], han[i] + suffix[i+2])
    return np.array([min(0., p*n + suffix[i+n] - suffix[i]) for p, i, n, _ in best[3]])


def features(best, log_cond, lex):
    text = best[1]
    odds = np.clip(log_cond - np.log(-np.expm1(np.minimum(-1e-8, log_cond))), -10, 10)
    rows = []
    for i, (_, _, n, _) in enumerate(best[3]):
        rows.append([odds[i], odds[i-1] if i else 0., odds[i+1] if i+1 < len(text) else 0.,
                     float(i == 0), float(i+1 == len(text)), float(n == 1),
                     math.log1p(i), math.log(len(text)-i),
                     math.log1p(lex.get(text[i-1:i+1], 0)) if i else 0.,
                     math.log1p(lex.get(text[i:i+2], 0))])
    return np.array(rows)


def training_cases():
    # Only LCCC training dialogue. The train split and document IDs come from social.tsv.
    pool = []
    for line in (ROOT / "data/corpus/lccc/social.tsv").open():
        split, raw, text, doc, _ = line.rstrip("\n").split("\t")
        if split == "train" and 4 <= len(text) <= 24:
            pool.append((sha256((doc+"|"+raw).encode()).digest(), raw, text))
    for digest, raw, text in sorted(pool)[:8192]:
        cut = digest[8] % (len(text)-2) if digest[9] % 2 else 0
        yield text[max(0,cut-8):cut], raw[cut*2:len(raw)-digest[10]%2], text[cut:]


def infer(model, cases):
    for i in range(0, len(cases), 32):
        batch = cases[i:i+32]
        outputs = model.search([(l, raw) for l, raw, _ in batch], with_scores=True)
        for row, (paths, scores) in zip(batch, outputs, strict=True):
            yield row, paths, scores


def fit(model, lex):
    rows, labels = [], []
    for (_, _, gold), paths, scores in infer(model, list(training_cases())):
        best = paths[0]
        if any(c.isascii() for c in best[1]):
            continue
        xs = features(best, conditional(best, scores), lex)
        # A prefix is correct only until the first incorrect character. Later
        # characters cannot tell us the conditional survival rate after a miss.
        for x, c, t in zip(xs, best[1], gold, strict=True):
            rows.append(x)
            labels.append(float(c == t))
            if c != t:
                break
    x = torch.tensor(np.stack(rows), dtype=torch.double)
    y = torch.tensor(labels, dtype=torch.double)
    head = torch.nn.Linear(x.shape[1], 1, dtype=torch.double)
    opt = torch.optim.LBFGS(head.parameters(), max_iter=80, line_search_fn="strong_wolfe")

    def loss():
        opt.zero_grad()
        result = F.binary_cross_entropy_with_logits(head(x).flatten(), y)
        result.backward()
        return result

    opt.step(loss)
    print("conditional labels", len(y), "first errors", int((1-y).sum()), "loss", loss().item())
    FILE.write_text(json.dumps(dict(weight=head.weight[0].tolist(), bias=head.bias.item())))


class PrefixHead:
    def __init__(self, model):
        self.lex = {word: freq for word, _, freq in model.head.words.lex.pairs}
        config = json.loads(FILE.read_text())
        self.weight = np.array(config["weight"])
        self.bias = config["bias"]

    def score(self, best, scores):
        logp = conditional(best, scores)
        if any(c.isascii() for c in best[1]):
            return logp, logp
        z = features(best, logp, self.lex) @ self.weight + self.bias
        return logp, -np.logaddexp(0., -z)


def suggest(best, raw, logp, *, paths=(), frequency=None):
    # Compare the complete answer with dropping one whole output symbol at
    # a time. Select at most two large jumps, displayed longest first.
    mass = np.exp(logp.cumsum())
    text = best[1]
    choices = []
    for n in range(len(text)-1, 1, -1):
        if text[n-1].isascii() and text[n].isascii():
            continue
        jump = mass[n-1] - mass[n]
        if jump >= min(.25, .02*len(text)):
            choices.append((jump * (n-1), n))
    cuts = set()
    for _, n in sorted(choices, reverse=True)[:2]:
        # A competing continuation can reveal a word even when our first path
        # got its second character wrong. Never move into a run of ASCII.
        if frequency and n > 2 and not text[n-1].isascii():
            crossing = max((frequency.get(p[1][n-1:n+1], 0) for p in paths
                            if p[1].startswith(text[:n])), default=0)
            if crossing > frequency.get(text[n-2:n], 0):
                n -= 1
        cuts.add(n)
    result = []
    for n in sorted(cuts, reverse=True):
        end = best[3][n][1]
        result.append(dict(text=text[:n], rest=raw[end:], confidence=float(mass[n-1]),
                           longer=float(mass[n])))
    return result


def variants(head, paths, scores, raw):
    best = paths[0]
    original, calibrated = head.score(best, scores)
    yield "raw", original, suggest(best, raw, original)
    yield "calibrated", calibrated, suggest(best, raw, calibrated)
    yield "words", original, suggest(best, raw, original, paths=paths, frequency=head.lex)


def evaluate(model, head, cases):
    from collections import Counter
    from general.windows import word_breaker
    segment = word_breaker(ROOT/"data/corpus/sources/jieba/jieba-dict.txt")
    stats = {}
    for (_, raw, gold), paths, scores in infer(model, cases):
        boundaries = {t[:n] for t in gold for n in segment(t)}
        for mode, logp, choices in variants(head, paths, scores, raw):
            counts = stats.setdefault(mode, Counter())
            text = paths[0][1]
            mass = np.exp(logp.cumsum())
            labels = [any(t.startswith(text[:n]) for t in gold) for n in range(2, len(text)+1)]
            counts.update(positions=len(labels), squared=float(np.square(mass[1:]-labels).sum()))
            correct = [c["text"] for c in choices if any(t.startswith(c["text"]) for t in gold)]
            hit = bool(correct)
            whole = sum(t in boundaries for t in correct)
            counts.update(whole=whole, split=len(correct)-whole, useful_word=int(whole>0 and text not in gold))
            counts.update(n=1, offered=int(bool(choices)), first_wrong=int(text not in gold),
                          useful=int(hit and text not in gold),
                          wrong_offer=int(bool(choices) and not hit))
    for mode, counts in stats.items():
        print(mode, "Brier", round(counts.pop("squared")/counts["positions"], 4), dict(counts))


if __name__ == "__main__":
    from general.check_dialogue import SNAPSHOT, read
    parser = argparse.ArgumentParser()
    parser.add_argument("--fit", action="store_true")
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.manual_seed(17)
    model = load_refiner("large")
    if args.fit:
        fit(model, {w:f for w,_,f in model.head.words.lex.pairs})
    head = PrefixHead(model)
    # No duplicated two-character slices. A cut requires at least three characters.
    cases = [(r["left"], r["keys"], r["targets"]) for r in read(SNAPSHOT) if len(r["keys"]) >= 5]
    evaluate(model, head, cases)
    if args.local:
        from general.check_feedback import prefix_examples
        rows = prefix_examples()
        matches, available = {}, 0
        for (_, raw, chosen), paths, scores in infer(model, rows):
            available += paths[0][1].startswith(chosen)
            for mode, _, choices in variants(head, paths, scores, raw):
                matches[mode] = matches.get(mode, 0) + any(c["text"] == chosen for c in choices)
        print("chosen multi-character prefix", len(rows), "on top path", available,
              "offered", matches)
