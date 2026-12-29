"""Build a self-contained offline architecture and benchmark explorer."""

from pathlib import Path
import json

here = Path(__file__).resolve().parent
results = here.parents[1] / "flytype/results"
rows = json.loads((results / "refined.json").read_text())
assert len(rows) == 128 and all(r["app"] == r["base"] for r in rows)
assert (results / "013.tsv").read_bytes() == (results / "014.tsv").read_bytes()
for row, line in zip(rows, (results / "016.tsv").read_text().splitlines()):
    group, keys, target, base, new = line.split("\t")
    assert (group, keys, target) == (row["group"], row["keys"], row["target"])
    row["app"] = new.split(",")
# The view renders plain Chinese strings and ASCII keys only.
for row in rows:
    assert not any(c in str(row) for c in "<>&")
template = (here / "architecture.template.html").read_text()
data = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
(here / "architecture.html").write_text(template.replace("__ROWS__", data))
