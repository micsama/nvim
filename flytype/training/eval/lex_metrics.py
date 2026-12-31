"""Shared metrics for held-out word probes."""
from training.model.key_actions import OUT

PROBE = OUT / "lex-probe.jsonl"


def measure(counts, before, after, gold):
    a, b = before[0] in gold, after[0] in gold
    counts.update(n=1, before=int(a), after=int(b), gain=int(b and not a),
                  lost=int(a and not b), before3=int(not gold.isdisjoint(before)),
                  after3=int(not gold.isdisjoint(after)))


def at_offset(text, word, start):
    offset = 0
    for i, c in enumerate(text):
        if offset == start:
            return text.startswith(word, i)
        offset += 1 if c.isascii() else 2
    return False
