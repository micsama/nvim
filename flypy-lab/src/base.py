"""Generate local frequency candidates from the training data, without model weights."""
from collections import Counter, defaultdict
from pathlib import Path
import json
root = Path(__file__).resolve().parents[1]
freq = defaultdict(Counter)
for line in (root/'data/examples.jsonl').read_text().splitlines():
    record = json.loads(line)
    if record['split'] != 'train' or 'E' in record['mask']:
        continue
    for word, keys in record['alignment']:
        freq[keys][word] += 1
table = {key: [word for word, _ in counts.most_common()] for key, counts in freq.items()}
(root/'data/base.json').write_text(json.dumps(table,ensure_ascii=False))
