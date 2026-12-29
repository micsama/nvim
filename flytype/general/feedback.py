"""Read-only feedback summary. No training or exporting of raw entries."""

import json
from collections import Counter
from pathlib import Path


def summarize(path):
    counts = Counter()
    if not path.exists():
        return counts
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                counts["incomplete"] += 1
                continue
            picks = event.get("picks", [])
            if event["action"] == "backspace":
                counts["immediate_backspace"] += 1
            elif picks:
                counts["commits"] += 1
                counts["context"] += any(p["left"] for p in picks)
                counts["segmented"] += len(picks) > 1
                counts["edits"] += event.get("edits", 0)
                counts["alternate"] += any(p["rank"] > 1 for p in picks)
                counts["first_space"] += (
                    event["action"] == "space"
                    and len(picks) == 1
                    and picks[0]["rank"] == 1
                )
    return counts


if __name__ == "__main__":
    folder = Path.home() / "Library/Application Support/FlypyLab/Feedback"
    for name in ("ime", "trial"):
        c = summarize(folder / (name + ".jsonl"))
        print(
            f"{name}  中文上屏 {c['commits']}  有前文 {c['context']}  空格首选 {c['first_space']}  改选 {c['alternate']}  分段 {c['segmented']}  组字退格 {c['edits']}  紧接退格 {c['immediate_backspace']}  不完整行 {c['incomplete']}"
        )
