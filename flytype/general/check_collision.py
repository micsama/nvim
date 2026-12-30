"""Guard against copying English spellings on genuine Han queries with context."""
import sys
from collections import Counter
import torch

from general.check_dialogue import DEV, read
from general.span_search import Decoder


def report(mode):
    model = Decoder(mode)
    rows = [r for r in read(DEV / "dev.jsonl") if r["left"] and r["keys"] in model.lex.english]
    stats = Counter()
    for i in range(0, len(rows), 32):
        batch = rows[i:i+32]
        outputs = model.infer([(r["left"], r["keys"]) for r in batch])
        for r, (ranked, _, _) in zip(batch, outputs, strict=True):
            best = ranked[0][1]
            stats.update(n=1, correct=int(best in r["targets"]),
                         english=int(best == r["keys"]), latin=int(any(c.isascii() for c in best)))
    print(mode, dict(stats), flush=True)


if __name__ == "__main__":
    torch.set_num_threads(1)
    for name in sys.argv[1:]:
        report(name)
