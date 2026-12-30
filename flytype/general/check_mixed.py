"""Check script supervision, paired tails and disjoint raw keyboard inputs."""
from general.mixed_benchmark import records, variants
from general.script_model import DATA, typed
from general.prepare import convert
import json


def check():
    held = set()
    for split in ("test", "dev"):
        seen = set()
        pairs = set()
        halves = set()
        for row in records(split):
            raw, mask = row["raw"], row["mask"]
            assert len(raw) == len(mask) <= 64
            assert raw.lower() not in held
            seen.add(raw.lower())
            if row["group"] == "han":
                assert set(mask) == {"Z"}
            elif row["group"] == "english":
                assert set(mask) == {"E"}
            else:
                assert set(mask) == {"E", "Z"}
                for text in row["targets"]:
                    source = convert(text)
                    assert (raw, mask) in variants(typed(source), source["mask"])
            if mask.count("Z") % 2:
                assert mask.endswith("Z")
                halves.add((row["group"], raw, mask))
            elif mask.endswith("ZZ"):
                pairs.add((row["group"], raw[:-1], mask[:-1]))
        assert pairs == halves
        print(split, len(seen), "distinct lowercase queries")
        held.update(seen)
    n = 0
    training = set()
    for line in DATA.open():
        row = json.loads(line)
        assert typed(row).lower() == row["keys"]
        for s, _ in variants(row["keys"], row["mask"]):
            assert s not in held
            if row["split"] == "train":
                training.add(s)
            else:
                assert s not in training
        n += 1
    print("PASS", n, "training and internal validation examples disjoint from frozen mixed inputs")


if __name__ == "__main__":
    check()
