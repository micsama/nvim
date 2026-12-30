"""Verify the frozen public inputs against the training corpus before a comparison."""
from collections import defaultdict
import json

from general.benchmark import OUT, ROOT, matches, training_texts
from general.benchmark_eval import measure
from general.scale_eval import heldout


def verify(split):
    vocab = json.loads((ROOT / "private/cursor-modern/config.json").read_text())
    known = set(vocab["context_chars"])
    visible, queries = set(), set()
    halves = defaultdict(set)
    expected = defaultdict(set)
    for line in (OUT / f"{split}.jsonl").open():
        r = json.loads(line)
        left, k, targets = r["left"], r["keys"], r["targets"]
        assert len(left) <= 8 and known.issuperset(left)
        assert (left, k) not in queries
        queries.add((left, k))
        if len(k) % 2:
            halves[left, k].update(targets)
        else:
            expected[left, k[:-1]].update(targets)
        for t in targets:
            assert len(t) == (len(k)+1)//2 and 3 <= len(left+t) <= 24
            visible.add(left+t)
    assert expected == halves and visible
    print(split, len(queries), "queries,", len(visible), "visible strings")
    return queries, visible


if __name__ == "__main__":
    rows = [dict(group="word", keys="wom", targets=["我妈", "我妹"])] * 3
    result = measure(rows, [["我妹"], ["我们", "我妈"], ["我"]])
    assert result["word/half"] == dict(n=3, top1=1, top3=2, chars=6, errors=3, missing=1)
    diff = measure(rows, [["我妹"], ["我妈"], []], [["我妈"], [], ["我妹"]])
    assert diff["word/half"]["gained"] == diff["word/half"]["lost"] == 1
    dev, d = verify("dev")
    test, t = verify("test")
    assert dev.isdisjoint(test)
    assert not any(matches(t, d)) and not any(matches(d, t))
    assert not any(matches(t | d, training_texts()))
    assert (dev | test).isdisjoint((left[-8:], k) for _, left, k, _ in heldout())
    print("PASS  disjoint splits, training spans, historic queries and full/half answer sets")
