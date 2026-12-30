"""Offline whole-word alternatives on top of aligned parallel predictions."""
from collections import Counter, defaultdict


class WholeWords:
    def __init__(self, abc, lex):
        self.english = lex.words
        self.frequency = {text: freq for text, _, freq in lex.pairs}
        self.han = defaultdict(dict)
        for text, keys, freq in lex.pairs:
            if all(c in abc.choices.get(keys[2*i:2*i+2], "") for i, c in enumerate(text)):
                self.han[keys][text] = freq
        self.best = {k: max(words, key=words.get) for k, words in self.han.items()}

    def propose(self, raw, best):
        # Only change a complete pair of Han characters. Prefer the least
        # certain span and never split a character or consume an extra key.
        _, text, _, spans = best
        edits = []
        for j, ((lp, start, n, _), (rp, _, m, _)) in enumerate(zip(spans, spans[1:])):
            if n != 2 or m != 2:
                continue
            key = raw[start:start+4]
            word = self.best.get(key)
            if word and word != text[j:j+2]:
                edits.append((lp+rp, j, text[:j]+word+text[j+2:]))
        return min(edits)[2] if edits else None

    def expand(self, raw, ranked):
        texts = [p[1] for p in ranked]
        if raw.lower() in self.english and texts[0] != raw:
            return list(dict.fromkeys([texts[0], raw, *texts[1:]]))
        proposal = self.propose(raw, ranked[0])
        if not proposal or proposal in texts:
            return texts
        return texts + [proposal]


if __name__ == "__main__":
    import torch
    from general.key_refine import load_refiner
    from general.key_pool import cases
    from general.check_feedback import clean
    from general.check_dialogue import SNAPSHOT, read

    torch.set_num_threads(1)
    model = load_refiner("large")
    words = WholeWords(model.abc, model.head.words.lex)
    rows = list(cases(False))
    rows.extend(("public-"+r["mode"], r["left"], r["keys"], set(r["targets"])) for r in read(SNAPSHOT))
    rows.extend((r["group"], r["left"], r["keys"], set(r["targets"])) for r in clean())
    stats = defaultdict(Counter)
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        outputs = model.search([(l, k) for _, l, k, _ in batch])
        for (group, left, raw, gold), ranked in zip(batch, outputs, strict=True):
            a = [p[1] for p in ranked]
            expanded = words.expand(raw, ranked)
            assert a[0] == expanded[0] and set(a).issubset(expanded)
            for candidate in expanded:
                model.abc.align(left, raw, candidate)
            # Contrast the expanded pool with forcing a new word into three slots.
            b = expanded[:2] + expanded[3:] if len(expanded) == 4 and expanded[:3] == a else expanded[:3]
            old, new = not gold.isdisjoint(a), not gold.isdisjoint(b)
            stats[group].update(n=1, changed=int(a!=b), old=int(old), new=int(new),
                                expanded=int(not gold.isdisjoint(expanded)),
                                gained=int(new and not old), lost=int(old and not new))
    for group, score in stats.items():
        print(group, dict(score))
