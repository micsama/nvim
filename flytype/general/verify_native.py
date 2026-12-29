"""Native end-to-end candidate replay versus the frozen Python model."""

from general.eval import Predictor, predict, direct
from general.prepare_data import ROOT, BASE
import json


def main():
    net = Predictor("social-v1")
    reports = {}
    independent = {}
    terms = json.loads((ROOT.parent / "flypy-lab/build/terms.json").read_text())
    for name, old, new, count in [
        (
            "weibo",
            BASE.parent / "lccc/test-015.tsv",
            BASE.parent / "lccc/test-016.tsv",
            1500,
        ),
        ("tatoeba", BASE / "test-015.tsv", BASE / "test-016.tsv", 1500),
        ("diagnostic", ROOT / "results/014.tsv", ROOT / "results/016.tsv", 128),
    ]:
        lines = old.read_text().splitlines()
        assert len(lines) == count
        for a, b in zip(lines, new.read_text().splitlines(), strict=True):
            g, k, t, base, first = a.split("\t")
            g1, k1, t1, base1, second = b.split("\t")
            assert (g, k, t, base) == (g1, k1, t1, base1)
            before, after = first.split(","), second.split(",")
            stats = reports.setdefault(
                g if name == "diagnostic" else name,
                dict(n=0, old=0, new=0, fixed=0, broken=0, old9=0, new9=0, parity=0),
            )
            stats["n"] += 1
            stats["old"] += before[0] == t
            stats["new"] += after[0] == t
            stats["fixed"] += before[0] != t and after[0] == t
            stats["broken"] += before[0] == t and after[0] != t
            stats["old9"] += t in before
            stats["new9"] += t in after
            assert before[0] in after
            s = net.scores(k)
            choices = direct(s)
            assert (choices[0] if choices else "") == predict(s, "", 0)
            assert len(set(choices)) == len(choices) and all(
                len(c) == len(t) for c in choices
            )
            d = independent.setdefault(
                g if name == "diagnostic" else name,
                dict(
                    n=0,
                    base=0,
                    current=0,
                    direct=0,
                    current3=0,
                    direct3=0,
                    current9=0,
                    direct9=0,
                    gain=0,
                    loss=0,
                    no_path=0,
                    reachable=0,
                ),
            )
            hit = choices[:1] == [t]
            d["n"] += 1
            d["base"] += base.split(",")[0] == t
            d["current"] += after[0] == t
            d["direct"] += hit
            d["current3"] += t in after[:3]
            d["direct3"] += t in choices[:3]
            d["current9"] += t in after
            d["direct9"] += t in choices
            d["gain"] += hit and after[0] != t
            d["loss"] += not hit and after[0] == t
            d["no_path"] += not choices
            d["reachable"] += len(s) == len(t) and all(
                c in chars for (chars, _), c in zip(s, t)
            )
            expect = before[0]
            if k not in terms and 10 <= len(k) <= 48:
                if s:
                    expect = predict(s, expect, 2.5)
            stats["parity"] += expect == after[0]
    print(independent)
    (ROOT / "results/direct-016.json").write_text(json.dumps(independent, indent=2))
    assert all(x["parity"] == x["n"] for x in reports.values())
    (ROOT / "results/native-016.json").write_text(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()
