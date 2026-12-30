"""Public development-only probe of temporary lexicon additions. No disk writes."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
import re
from statistics import median

import torch

from general.check_word_help import measure
from general.key_actions import OUT
from general.key_lexicon import DATA, Hints
from general.key_prior import WordEvidence
from general.key_span import vocabulary
from general.span_search import Decoder

DEV = OUT.parent / "benchmark-v1/dev.jsonl"
TOKEN = re.compile("[a-zA-Z0-9]+")


def texts():
    for line in (DATA/"script-labels.jsonl").open():
        r = json.loads(line)
        if r["split"] == "train":
            yield r["target"]
    for line in (OUT/"extra-sources.jsonl").open():
        source, _, _, left, _, target = json.loads(line)
        yield left+target
    for filename in ("modern", "lccc/social"):
        for line in (DATA/(filename+".tsv")).open():
            fields = line.split("\t")
            if filename == "modern" or fields[0] == "train":
                yield fields[2].strip()


def held_out(lex, *, additional=()):
    rare = {s for s,n,_ in map(str.split,(DATA/"sources/jieba/jieba-dict.txt").open())
            if len(s)==2 and int(n)<10}
    options = defaultdict(list)
    for line in DEV.open():
        row = json.loads(line)
        raw = row["keys"]
        if len(raw)%2 or len(raw)<6 or len(row["targets"])!=1:
            continue
        text, = row["targets"]
        for j in range(len(text)-1):
            word = text[j:j+2]
            if word in rare:
                options[word].append(("han", row["left"], raw, text, raw[2*j:2*j+4], 2*j))
    for line in (OUT.parent/"mixed-v1/dev.jsonl").open():
        row = json.loads(line)
        if row["group"]!="mixed" or row["mask"].count("Z")%2 or len(row["targets"])!=1:
            continue
        text = row["targets"][0].lower()
        terms = TOKEN.findall(text)
        if len(terms)==1 and re.fullmatch("[a-z]{3,16}",terms[0]):
            options[terms[0]].append(("english", "", row["raw"].lower(), text, terms[0],
                                      row["mask"].index("E")))
    blocked = set(lex.words) | {t for t,_,_ in lex.pairs}
    from itertools import chain
    for t in chain(texts(), additional):
        blocked.update(TOKEN.findall(t.lower()))
        for i in range(len(t)-1):
            if t[i:i+2] in options:
                blocked.add(t[i:i+2])
    selected, used, counts = [], set(), Counter()
    for word in sorted(options.keys()-blocked, key=lambda s:sha256(s.encode()).digest()):
        for group, left, raw, gold, code, start in sorted(options[word]):
            if counts[group] < 100 and (left,raw) not in used:
                assert raw[start:start+len(code)] == code
                selected.append((group,left,raw,gold,word,code,start))
                used.add((left,raw))
                counts[group] += 1
                break
    # Hold out other phrases that have a conflicting reading. Insert the same
    # shared lexicon for the whole batch, with no information about position.
    codes = {code for g,_,_,_,_,code,_ in selected if g=="han"}
    additions = {w for g,_,_,_,w,_,_ in selected}
    controls = []
    for line in DEV.open():
        r = json.loads(line)
        raw = r["keys"]
        if len(raw)%2 or len(r["targets"])!=1 or (r["left"],raw) in used:
            continue
        gold, = r["targets"]
        if any(raw[i:i+4] in codes for i in range(0,len(raw)-3,2)) and not any(w in gold for w in additions):
            controls.append(("conflict",r["left"],raw,gold,"","",0))
    controls.sort(key=lambda r:sha256((r[1]+r[2]).encode()).digest())
    return selected + controls[:100]


def temporary(model, rows):
    lex = Hints()
    han = int(median(n for _,_,n in lex.pairs))
    en = int(median(n for _,n in lex.words.values()))
    print("temporary counts",han,en)
    for group,_,_,_,word,code,_ in rows:
        if group=="han":
            lex.pairs.append((word,code,han))
        elif group=="english":
            node = lex.trie
            for c in word:
                node = node.setdefault(c,{})
            node[""] = round(100*math.log1p(en))
            lex.words[word] = [word,en]
    old = model.frozen.head.words
    new = WordEvidence(model.abc, old.gate[0].in_features, lex=lex)
    new.load_state_dict(old.state_dict())
    model.frozen.head.words = new.eval()
    model.index, model.entries = vocabulary(model.abc,lex)


def run():
    torch.set_num_threads(1)
    model = Decoder("joint")
    rows = held_out(model.model.frozen.head.words.lex)
    print("distinct terms and controls",Counter(r[0] for r in rows), flush=True)
    def outputs(bare):
        out = []
        for i in range(0,len(rows),32):
            qs = [(r[1],r[2]) for r in rows[i:i+32]]
            if bare:
                batch = model.model.frozen.search(qs, words=False)
            else:
                batch = (p for p,_,_ in model.infer(qs))
            out.extend([[p[1] for p in paths[:3]] for paths in batch])
        return out
    bare = outputs(True)
    normal = outputs(False)
    temporary(model.model, rows)
    extra = outputs(False)
    stats = defaultdict(Counter)
    for (group,left,raw,gold,word,_,start),a,b,c in zip(rows,bare,normal,extra,strict=True):
        for mode,current in (("bare",a),("standard",b),("added",c)):
            tally = stats[group,mode]
            measure(tally,{gold},b,current)
            tally["changed"] += current[0] != b[0]
            if word:
                offset = 0
                for j, char in enumerate(current[0]):
                    if offset == start:
                        tally["term_in_first"] += current[0].startswith(word,j)
                        break
                    offset += 1 if char.isascii() else 2
    for name, tally in sorted(stats.items()):
        print(name,dict(tally))


if __name__ == "__main__":
    run()
