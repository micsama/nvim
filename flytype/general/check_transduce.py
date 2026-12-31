"""One beam implementation for the text baseline, joint model and dynamic words."""
import argparse
from collections import Counter, defaultdict
from heapq import nlargest
import json
import math
import re
import time

import numpy as np
import torch
from torch.nn.utils.rnn import pad_sequence
from safetensors.torch import load_file

from general.transduce import Transducer, OUT, START
from general.key_actions import han_keys
from general.key_lexicon import Hints
from general.key_matches import Matches, LIMIT
from general.joint_lexicon import Lexicon, PUBLIC_LIMIT, WIDTH, select

ENGLISH = ("transduce-english", "transduce-adapt", "transduce-focus", "transduce-phrases")


def dev_cases():
    from general.check_keys import probe_groups
    for line in (OUT.parent / "benchmark-v1/dialogue-dev.jsonl").open():
        row = json.loads(line)
        yield row["group"]+"-"+row["mode"],row["left"],row["keys"],set(row["targets"])
    for (group,_), rows in probe_groups():
        for r in rows:
            yield "mixed-dev/"+group, "", r["raw"].lower(), {s.lower() for s in r["targets"]}


def set_english(net, lex):
    net.matches = Matches(net.abc, lex)
    net.entries = torch.from_numpy(net.matches.entries).to(net.allowed.device)


def load(mode, lex=None, *, lccc=False):
    model = Transducer((lex or Hints()) if mode == "transduce-words" else None,
                       limited=mode == "transduce-limited", english=mode in ENGLISH,
                       focus=mode == "transduce-focus", phrases=mode == "transduce-phrases")
    if model.phrases is not None:
        model.lexicon = Lexicon(model.abc)
    if model.english is not None:
        set_english(model, lex or Hints())
    weights = load_file(OUT / (mode + ("-lccc" if lccc else "")) / "model.safetensors")
    if mode == "causal":
        model.history.load_state_dict(weights)
    else:
        model.load_state_dict(weights)
    return model.eval()


def insert(bucket, text, score):
    # The history and the key offset are identical, regardless of segmentation.
    bucket[text] = float(np.logaddexp(bucket[text], score)) if text in bucket else score


def histories(net, seqs):
    device = net.allowed.device
    width = max(map(len, seqs))
    seq = torch.tensor([s+[0]*(width-len(s)) for s in seqs], device=device)
    last = torch.tensor([len(s)-1 for s in seqs], device=device)
    states, _ = net.history(seq)
    return states[torch.arange(len(seqs), device=device), last]


class Replay:
    """Keep one frame of causal text states. Always recompute key-dependent scores."""
    def __init__(self, net, beam=4, lm_only=False):
        self.net, self.beam, self.lm_only = net, beam, lm_only
        self.previous = {}
        self.left = None

    def __call__(self, left, raw):
        if left != self.left:
            self.previous.clear()
            self.left = left
        current = {}
        result, = search(self.net, [(left, raw)], self.beam, lm_only=self.lm_only,
                         cache=(self.previous, current))
        self.previous = current
        return result


@torch.inference_mode()
def search(net, queries, beam=4, *, lm_only=False, cache=None):
    queries = [(re.split(r"[\W_]", left)[-1], raw) for left, raw in queries]
    result = _search(net, queries, beam, lm_only, cache)
    retry = [i for i, (_, raw) in enumerate(queries)
             if han_keys(raw) != raw and result[i] and all(not c.isascii() for c in result[i][0])]
    if retry:
        normalized = _search(net, [queries[i] for i in retry], beam, lm_only, cache, normalize=True)
        for i, candidates in zip(retry, normalized, strict=True):
            result[i] = candidates
    return result


def _search(net, queries, beam, lm_only, cache, normalize=False):
    abc = net.abc
    device = net.allowed.device
    tokens = [abc.input(l, r) for l, r in queries]
    starts = [len(seq)-len(r) for seq, (_,r) in zip(tokens, queries, strict=True)]
    ids = pad_sequence([torch.tensor(x) for x in tokens], batch_first=True).to(device)
    _, codes = net.keys.layout(ids)
    padded = torch.nn.functional.pad(codes, (0,2))
    matches = None
    if net.english is not None:
        matches = np.zeros(tuple(ids.shape), dtype=np.int32)
        for i, (_, raw) in enumerate(queries):
            matches[i, starts[i]:len(tokens[i])] = net.matches.lookup(raw)[:, 2*LIMIT]
        matches = torch.from_numpy(matches).to(device)
    encoded = ids
    if normalize:
        spellings = [torch.tensor(abc.input(l, han_keys(r))) for l, r in queries]
        encoded = pad_sequence(spellings, batch_first=True).to(device)
    enc = None if lm_only else net.encode(encoded, matches)
    memory = net.focus.prepare(enc, ids) if net.focus is not None and not lm_only else None
    source = [[START]+s[:off-1] for s,off in zip(tokens, starts, strict=True)]
    beams = [[{"":0.}] + [{} for _ in raw] for _,raw in queries]

    hits = [net.lexicon.lookup(r) for _,r in queries] if net.phrases is not None and not lm_only else None

    def score(positions, h, prefixes):
        row, at = torch.tensor(positions, device=device).unbind(1)
        pairs = [None] * len(positions)
        code, literal = codes[row,at], ids[row,at]
        if lm_only:
            # Normalize over the entire text alphabet before masking.
            allowed = net.allowed[code].clone()
            allowed[:,0] = literal
            scores = net.history.out(h).log_softmax(-1).gather(-1,allowed.clamp_min(0))
            scores.masked_fill_(allowed < 0, -torch.inf)
        else:
            x = enc[row, at]
            if memory is not None:
                x = net.focus(memory, row, at, x, h)
            same_key = device.type == "cpu" and len(queries) == 1 and len(set(positions)) == 1
            scores = net.joint(x, h, code, literal, same_key=same_key)
            if hits is not None:
                items = np.zeros((len(positions), WIDTH, 9), np.float32)
                for i, ((r, offset), prefix) in enumerate(zip(positions, prefixes, strict=True)):
                    found = select(hits[r][offset-starts[r]], prefix)
                    if found:
                        items[i,:len(found)] = found
                scores = net.phrases(x, h, scores, torch.from_numpy(items).to(device))
        singles = scores.size(1)
        if net.words is not None and not lm_only:
            following = padded[row,at+2]
            word, a, b = net.words(net,x,h,code,following,scores)
            scores = torch.cat((scores, word),-1)
            pairs = torch.stack((net.allowed[code].gather(1,a),
                                 net.allowed[following].gather(1,b)), -1).tolist()
        if not lm_only:
            scores = scores.log_softmax(-1)
        # Keep copy independently: it reaches another key offset than a full Han.
        vals, slots = scores[:,1:singles].topk(beam)
        parts = [scores[:,:1], vals, scores[:,singles:]]
        values = torch.cat(parts,-1).tolist()
        return list(zip(values, slots.tolist(), pairs, strict=True))

    # An old path is a proposal only. Rescore every reusable text state with
    # the new keys in a single batch. Expand only states reached by this beam.
    proposals = {}
    if cache is not None:
        previous, current = cache
        reusable = [k for k in previous if k[0] < len(queries[0][1])]
        if reusable:
            old = torch.stack([previous[k] for k in reusable])
            scored = score([(0, starts[0]+off) for off, _ in reusable], old, [t for _,t in reusable])
            proposals = dict(zip(reusable, scored, strict=True))

    for off in range(max(len(b)-1 for b in beams)):
        live = [(r, text, s) for r,b in enumerate(beams) if off < len(b)-1
                for text,s in nlargest(beam,b[off].items(),key=lambda p:p[1])]
        if not live:
            continue
        if cache is None:
            seqs = [source[r]+[abc.ids[c] for c in text] for r, text, _ in live]
            positions = [(r, starts[r]+off) for r, _, _ in live]
            ranked = score(positions, histories(net, seqs), [t for _,t,_ in live])
        else:
            keys = [(off, text) for _, text, _ in live]
            missing = [k for k in keys if k not in proposals]
            if missing:
                seqs = [source[0]+[abc.ids[c] for c in text] for _, text in missing]
                h = histories(net, seqs)
                current.update(zip(missing, h.unbind(), strict=True))
                scored = score([(0, starts[0]+off)]*len(missing), h, [t for _,t in missing])
                proposals.update(zip(missing, scored, strict=True))
            current.update((k, previous[k]) for k in keys if k in previous)
            ranked = [proposals[k] for k in keys]
        for (r, text, prev), (vs, js, pair_ids) in zip(live, ranked, strict=True):
            raw = queries[r][1]
            bucket = beams[r]
            insert(bucket[off+1], text+raw[off], prev+vs[0])
            key = han_keys(raw[off:off+2])
            for v, slot in zip(vs[1:1+beam],js,strict=True):
                if math.isfinite(v):
                    insert(bucket[off+len(key)], text+abc.choices[key][slot], prev+v)
            for w,v in enumerate(vs[1+beam:]):
                if math.isfinite(v):
                    a,b = pair_ids[w]
                    insert(bucket[min(off+4,len(raw))], text+abc.tokens[a]+abc.tokens[b], prev+v)
    return [nlargest(beam, b[-1], key=b[-1].get) for b in beams]


def phrase_probe(net, beam):
    from general.lex_metrics import PROBE, at_offset, measure
    rows = [r for r in map(json.loads, PROBE.open()) if r[0] in ("han", "conflict")]
    queries = [(r[1],r[2]) for r in rows]
    def run():
        return [v for i in range(0,len(rows),48) for v in search(net, queries[i:i+48], beam)]

    reference = run()
    def compare(label):
        stats = defaultdict(Counter)
        for row, a, b in zip(rows, reference, run(), strict=True):
            group, _, _, gold, word, _, start = row
            s = stats[group]
            measure(s, a, b, {gold})
            s["changed"] += int(a[0] != b[0])
            if word:
                s["term_before"] += int(at_offset(a[0], word, start))
                s["term_after"] += int(at_offset(b[0], word, start))
        for key, s in stats.items():
            print(label, key, json.dumps(s), flush=True)

    # Identical dictionary for all queries, including the homophone controls.
    for strength in (.33, 1.):
        for group, _, _, _, word, code, _ in rows:
            if group == "han":
                net.lexicon.remember(code, word, strength)
        compare(f"personal-{strength}")
    net.lexicon.personal.clear()
    added = defaultdict(list)
    for group, _, _, _, word, code, _ in rows:
        if group == "han":
            for key in (code, code[:-1]):
                added[key].append((50,word))
    for key, items in added.items():
        for word, evidence in net.lexicon.groups.get(key, ()):
            items.append((round(math.expm1(5*evidence[0][1])), word))
        net.lexicon.add_group(key, sorted(items, reverse=True)[:PUBLIC_LIMIT])
    compare("public-50")


def new_words(net, beam):
    if net.phrases is not None:
        return phrase_probe(net, beam)
    from statistics import median
    from general.lex_metrics import PROBE, at_offset, measure
    from general.key_span import vocabulary

    rows = [json.loads(line) for line in PROBE.open()]
    english = net.english is not None
    rows = [r for r in rows if (r[0] == "english") == english]
    queries = [(r[1], r[2]) for r in rows]

    def run():
        for i in range(0, len(queries), 32):
            yield from search(net, queries[i:i+32], beam)

    before = list(run())
    lex = Hints()
    if english:
        freq = int(median(n for _, n in lex.words.values()))
        lex.words.update({r[4]: [r[4], freq] for r in rows})
        set_english(net, lex)
    else:
        freq = int(median(n for _, _, n in lex.pairs))
        lex.pairs.extend((word, code, freq) for group, _, _, _, word, code, _ in rows if group == "han")
        index, entries = vocabulary(net.abc, lex)
        net.words.index = index.to(net.allowed.device)
        net.words.entries = entries.to(net.allowed.device)
    counts = defaultdict(Counter)
    for row, a, b in zip(rows, before, run(), strict=True):
        group, _, _, gold, word, code, start = row
        stats = counts[group]
        measure(stats, a[:3], b[:3], {gold})
        stats["changed"] += int(a[0] != b[0])
        if english:
            hit = net.matches.lookup(row[2])[start, 2*LIMIT]
            entry = net.matches.entries[hit]
            stats["retrieved"] += int(entry[0] == 0 and entry[1] == len(word))
        elif word:
            abc = net.abc
            group_id = index[abc.code(code, 0), abc.code(code, 2)]
            stats["retrieved"] += int(any(
                f and abc.choices[code[:2]][x-2] + abc.choices[code[2:]][y-2] == word
                for x, y, f in entries[group_id].tolist()))
        if word:
            stats["term_before"] += int(at_offset(a[0], word, start))
            stats["term_after"] += int(at_offset(b[0], word, start))
    for group, stats in counts.items():
        print(group, json.dumps(stats))


def samples(net, split):
    if split == "dev":
        yield from dev_cases()
    elif split in ("v1", "joint-test", "joint-dev"):
        file = "dev" if split == "v1" else split
        for line in (OUT.parent / f"benchmark-v1/{file}.jsonl").open():
            r = json.loads(line)
            mode = "half" if len(r["keys"]) % 2 else "full"
            yield r["group"]+"-"+mode, r["left"], r["keys"], set(r["targets"])
    elif split == "collision":
        from general.check_switch import copy_cases
        from general.check_dialogue import read, DEV
        yield from copy_cases(net.abc)
        words = Hints().words
        for r in read(DEV / "dev.jsonl"):
            if r["left"] and r["keys"] in words:
                yield "collision", r["left"], r["keys"], set(r["targets"])
    elif split == "fresh":
        from general.compare_ab import test_rows
        for r in test_rows(split):
            yield r["group"], r["left"], r["keys"], set(r["targets"])
    elif split == "local":
        from general.check_feedback import clean
        for r in clean():
            yield r["group"], r["left"], r["keys"], set(r["targets"])


def benchmark(net, beam, lm_only):
    from general.check_keys import probe_groups
    durations = []
    changed = 0
    for _, rows in probe_groups(6):
        for r in rows:
            raw = r["raw"].lower()
            replay = Replay(net, beam, lm_only)
            for end in range(1, 1+min(len(raw), 32)):
                start = time.perf_counter()
                gold, = search(net, [("", raw[:end])], beam, lm_only=lm_only)
                mid = time.perf_counter()
                cached = replay("", raw[:end])
                durations.append([1000*(mid-start), 1000*(time.perf_counter()-mid)])
                changed += int(cached != gold)
    print("keys", len(durations)-10, "changed", changed, "ms P50 P95 [full, cached]",
          np.percentile(durations[10:], [50, 95], axis=0).round(2).tolist())


def report(mode, device, beam, split, keys, left, lccc=False, no_phrases=False):
    net = load(mode, lccc=lccc).to(device)
    if no_phrases:
        net.lexicon.enabled = False
    if split == "trial":
        replay = Replay(net, beam, mode == "causal")
        print("小鹤 · 联合模型试打    输入双拼键，或 前文 | 双拼键。空行退出。")
        print("例如  woysgithubkdfa    PyTorch启用 | cuda    这根管子很 | cuda")
        while True:
            try:
                line = input("› ").strip()
            except (EOFError, KeyboardInterrupt):
                return
            if not line:
                return
            context, sep, raw = line.rpartition("|")
            raw = raw.strip()
            if not re.fullmatch("[a-zA-Z0-9]{1,64}", raw):
                print("按键部分请输入 1 到 64 个字母或数字。")
                continue
            result = replay(context.strip() if sep else left, raw)
            print("   ".join(f"{i} {text}" for i, text in enumerate(result, 1)))
    if keys:
        for raw, result in zip(keys, search(net, [(left, k) for k in keys], beam,
                                            lm_only=mode == "causal"), strict=True):
            print(raw, *result)
        return
    if split == "bench":
        return benchmark(net, beam, mode == "causal")
    if split == "new":
        return new_words(net, beam)
    stats = defaultdict(Counter)
    rows = sorted(samples(net, split), key=lambda r:len(r[2]))
    size = 192 if split in ("v1", "joint-test", "joint-dev") and device.startswith("cuda") else 48
    for k in range(0,len(rows),size):
        if split in ("v1", "joint-test", "joint-dev") and k % (size*25) == 0:
            print(k, "/", len(rows), flush=True)
        batch = rows[k:k+size]
        out = search(net, [(l,r) for _,l,r,_ in batch], beam, lm_only=mode=="causal")
        for (group, left, raw, gold), choices in zip(batch,out,strict=True):
            for t in choices:
                net.abc.align(left,raw,t)
            tags = [group]
            if split == "dev":
                tags.append("mixed" if group.startswith("mixed-dev/") else "dialogue")
            if split in ("v1", "joint-test", "joint-dev"):
                tags.append("all")
            if split == "collision":
                stats[group]["literal"] += int(choices[0] == raw)
            for tag in tags:
                stats[tag].update(n=1, first=int(choices[0] in gold),
                                  three=int(not gold.isdisjoint(choices[:3])),
                                  covered=int(not gold.isdisjoint(choices)))
    for tag, values in sorted(stats.items()):
        print(mode + ("-lccc" if lccc else ""), tag, json.dumps(values), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("causal", "transduce", "transduce-words",
                                    "transduce-more", "transduce-limited", *ENGLISH))
    p.add_argument("--device", default="cpu")
    p.add_argument("--beam", type=int, default=4)
    p.add_argument("--lccc", action="store_true")
    p.add_argument("--no-phrases", action="store_true")
    p.add_argument("--split", choices=("dev", "v1", "joint-test", "joint-dev", "collision", "new", "fresh", "bench", "local",
                                       "trial"), default="dev")
    p.add_argument("--keys", nargs="+")
    p.add_argument("--left", default="")
    args = p.parse_args()
    if args.no_phrases and (args.mode != "transduce-phrases" or args.split == "new"):
        p.error("--no-phrases requires transduce-phrases and a fixed split.")
    if args.keys and any(not re.fullmatch("[a-zA-Z0-9]{1,64}", raw) for raw in args.keys):
        p.error("Expected 1 to 64 letters or digits per input.")
    if args.split == "new" and args.mode not in ("transduce-words", *ENGLISH):
        p.error("Use a model with a dynamic lexicon.")
    torch.set_num_threads(1)
    report(**vars(args))
