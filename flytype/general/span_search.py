"""Parallel input scores, word transitions and exact prefix probabilities."""
from collections import defaultdict
from heapq import nlargest

import numpy as np
import torch
from torch.nn.utils.rnn import pad_sequence

from general.key_span import LIMIT


def decode(abc, raw, logp, pairs, width=3):
    # A state is a consumed key offset and the previous Han action slot.
    # Only slots participating in the next word need their own histories.
    # Other paths share identical future scores and can be merged exactly.
    buckets = [defaultdict(list) for _ in range(len(raw)+1)]
    buckets[0][0] = [(0., "")]
    # At most LIMIT letters can be penalized by an incoming transition.
    top = logp[:,2:].topk(min(width+LIMIT, logp.shape[-1]-2)).indices.tolist()
    scores = logp.tolist()
    for i, k in enumerate(raw):
        prev = buckets[i]
        histories = {j:nlargest(width, v) for j,v in prev.items()}
        plain = nlargest(width, (p for beam in histories.values() for p in beam))
        for score, text in plain:
            buckets[i+1][0].append((score+scores[i][0], text+k))
        incoming = pairs.get(i-2, {})
        outgoing = pairs.get(i, {})
        starts = {a for a,_ in outgoing}
        ends = {b for _,b in incoming}
        code = raw[i:i+2]
        chars = abc.choices.get(code, "")
        ordinary = [s+2 for s in top[i] if s < len(chars) and s+2 not in ends][:width]
        for slot in starts | ends | set(ordinary):
            local = scores[i][slot] + (scores[i+1][1] if len(code)==2 else 0.)
            dest = buckets[i+len(code)][slot if slot in starts else 0]
            sources = plain
            if slot in ends:
                sources = nlargest(width, ((s+incoming.get((j,slot),0.), t)
                                           for j, beam in histories.items() for s,t in beam))
            for score, text in sources:
                dest.append((score+local, text+chars[slot-2]))
    return nlargest(width, (p for beam in buckets[-1].values() for p in beam))


@torch.no_grad()
def predict(model, queries):
    ids, hits = [], []
    for left, raw in queries:
        seq = model.abc.input(left, raw)
        freq = model.frozen.head.words.lex.english(raw)
        ids.append(torch.tensor(seq))
        hits.append(torch.tensor([0]*(len(seq)-len(raw)) + freq))
    tokens = pad_sequence(ids, batch_first=True)
    scores, a, b, freq, _, delta = model.predict(tokens, pad_sequence(hits, batch_first=True))
    for j, (_, raw) in enumerate(queries):
        start = len(ids[j])-len(raw)
        pairs = defaultdict(dict)
        for i,k in (freq[j]>0).nonzero().tolist():
            pairs[i-start][int(a[j,i,k]),int(b[j,i,k])] = float(delta[j,i,k])
        yield scores[j,start:start+len(raw)], pairs


def prefix_logp(abc, raw, text, logp, pairs):
    """Log conditional probabilities along a path, including all other completions."""
    lp = logp.double().numpy()
    suffix = [{0:0.} for _ in range(len(raw)+1)]
    for i in reversed(range(len(raw))):
        code = raw[i:i+2]
        width = len(code)
        incoming = pairs.get(i-2, {})
        n = len(abc.choices.get(code, ""))
        # Base partition excludes the incoming pair, but includes all later pairs.
        candidate = lp[i,2:2+n] + (lp[i+1,1] if width == 2 else 0.) + suffix[i+width][0]
        for slot, value in suffix[i+width].items():
            if slot:
                candidate[slot-2] += value - suffix[i+width][0]
        copy = lp[i,0] + suffix[i+1][0]
        suffix[i][0] = np.logaddexp(copy, np.logaddexp.reduce(candidate))
        for prev in {a for a,_ in incoming}:
            adjusted = candidate.copy()
            for (a,b),value in incoming.items():
                if a == prev:
                    adjusted[b-2] += value
            suffix[i][prev] = np.logaddexp(copy, np.logaddexp.reduce(adjusted))
    result = []
    prev = 0
    spans = []
    for (pos, _, _, action), c in zip(abc.align("", raw, text), text, strict=True):
        i = pos-1
        slot = action+1 if action else 0
        width = 2 if slot and i+1 < len(raw) else 1
        value = lp[i,slot] + (lp[i+1,1] if width == 2 else 0.)
        value += pairs.get(i-2, {}).get((prev,slot), 0.)
        tail = suffix[i+width]
        result.append(min(0., value + tail.get(slot,tail[0]) - suffix[i].get(prev,suffix[i][0])))
        spans.append((value/width, i, width, abc.ids[c]))
        prev = slot
    return np.array(result), tuple(spans)


class Decoder:
    """A single full-input pass. All model choices expose the same trial interface."""
    def __init__(self, mode):
        from general.key_span import load_span
        from general.key_refine import load_refiner
        from general.key_context import CONFIG, Context, WIDTH
        import json

        self.span = mode != "context"
        encoder = mode if mode in ("direct", "switch", "deep") else None
        if mode == "rank":
            encoder = "switch"
        self.model = load_span(encoder=encoder) if self.span else load_refiner("large")
        self.abc = self.model.abc
        self.context = Context() if mode != "span" else None
        self.width = WIDTH if self.context else 3
        if self.context:
            self.weights = np.array(json.loads(CONFIG.read_text()))
        net = self.model.frozen if self.span else self.model
        from general.key_words import WholeWords
        self.lex = WholeWords(self.abc, net.head.words.lex)
        self.ranker = None
        if mode == "rank":
            from general.key_rank import Ranker
            self.ranker = Ranker(self.context, self.lex)

    def infer(self, queries):
        if self.span:
            scores = predict(self.model,queries)
        else:
            scores = ((lp,{}) for _,lp in self.model.search(queries,with_scores=True))
        for (left, raw), (lp,pairs) in zip(queries,scores,strict=True):
            ranked = decode(self.abc,raw,lp,pairs,self.width)
            # Keep the original ordering model for a fully Han shortlist.
            if self.ranker and any(c.isascii() for _, text in ranked for c in text):
                ranked = self.ranker.rank(left, ranked)
            elif self.context:
                ranked = self.context.rank(left,ranked,self.weights)
            yield ranked, lp, pairs

    def trial(self, left, raw):
        from general.key_prefix import suggest
        ranked, lp, pairs = next(self.infer([(left,raw)]))
        score, text = ranked[0]
        # The final context layer ranks strings. Keep the full word lattice
        # for estimating cuts, including continuations outside the shortlist.
        logp, spans = prefix_logp(self.abc,raw,text,lp,pairs)
        top = [(score,text,None,spans), *ranked[1:3]]
        cuts = suggest(top[0],raw,logp,paths=top,frequency=self.lex.frequency)
        return self.lex.expand(raw,top), cuts
