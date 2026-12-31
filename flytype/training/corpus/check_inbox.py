"""Synthetic fixture, isolated from the user's inbox."""

import json
import tempfile
from pathlib import Path
from training.corpus.inbox import collect, reserved
from training.corpus.prepare import convert


def check():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "投放"
        src.mkdir()
        raw = "今晚打游戏吗？密码忘了。这个验证码又过期了！真嘟假嘟。玩 CS2 吗？我草。\n😄"
        stats = collect(root, raw, blocked=set())
        rows = [
            json.loads(r) for r in (root / "examples.jsonl").read_text().splitlines()
        ]
        assert {r["target"] for r in rows} == {
            "今晚打游戏吗",
            "密码忘了",
            "这个验证码又过期了",
            "真嘟假嘟",
            "玩CS2吗",
            "我草",
        }
        assert stats["added"] == 6 and next(src.iterdir()).read_text() == raw
        assert all(p.stat().st_mode & 0o077 == 0 for p in src.iterdir())
        assert collect(root, raw, blocked=set())["added"] == 0
        blocked = {convert("真嘟假嘟")["keys"]}
        extra = src / "extra.md"
        extra.write_text("今晚打游戏吗。" * 2 + "我今天加班" * 11)
        (src / "link.txt").symlink_to(extra)
        stats = collect(root, blocked=blocked)
        assert stats["files"] == 3 and stats["heldout"] == 2 and stats["duplicate"] >= 2
        assert "真嘟假嘟" not in (root / "examples.jsonl").read_text()
        extra.unlink()
        assert collect(root, blocked=set())["files"] == 2
        assert not (root / "examples.jsonl").stat().st_mode & 0o077
        data = root / "data"
        for name in ("corpus/tatoeba/aligned.tsv", "corpus/lccc/social.tsv"):
            path = data / name
            path.parent.mkdir(parents=True)
            path.write_text("train\tnihao\ndev\tvswf\n")
        (data / "cases.tsv").write_bytes(
            (Path(__file__).resolve().parents[2] / "data/cases.tsv").read_bytes()
        )
        heldout = reserved(data)
        assert "vswf" in heldout and "nihao" not in heldout
        assert collect(root, "我先看一下代码", blocked=heldout)["heldout"] >= 1
    print(
        "PASS  local paste, file import, deduplication, verbatim storage, code split, removal, mixed input, holdout"
    )


if __name__ == "__main__":
    check()
