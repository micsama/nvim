"""Small mixed corpus for a frozen-vocabulary cursor training trial."""
import json
import re
from general.prepare import convert
from general.dataset import ROOT
from general.train import codes

DATA = ROOT / "data/corpus"


def samples(groups, table):
    seen = {k for rows in groups.values() for k, _ in rows}

    def take(path, count):
        rows = []
        with (DATA / path).open() as f:
            for line in f:
                row = json.loads(line)
                t = row["text"].replace("，", "").replace("、", "").replace(" ", "")
                if not re.fullmatch("[一-鿿]{3,24}", t):
                    continue
                try:
                    k = row.get("keys") or convert(t)["keys"]
                except ValueError:
                    continue
                if k in seen or any(c not in table.get(q, "") for q, c in zip(codes(k), t, strict=True)):
                    continue
                seen.add(k)
                rows.append((k, t))
                if len(rows) == count:
                    break
        return rows

    social = take("rednote-sample.jsonl", 2600)
    tech_dev = take("tech/dev.jsonl", 500)
    tech = take("tech/train.jsonl", len(social) - 300)
    assert len(social) > 600
    return social[300:] + tech, {"rednote": social[:300], "tech": tech_dev}
