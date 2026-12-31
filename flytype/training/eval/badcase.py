"""Local IME inspection. Input text is data. Only --note appends to a separate notebook."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess

from training.eval.keymap import full_pinyin
from training.model.key_actions import han_keys
from training.corpus.prepare import READ
from training.eval.eval_sets import LOG, read
from training.corpus.typing_test import BUILD, OUT, samples

NOTES = OUT / "badcases.jsonl"
INSTALLED = Path.home() / "Library/Input Methods/Xiaohe.app/Contents/Resources"


def recent():
    for row in reversed(list(samples(list(read(LOG))))):
        item = {k: row[k] for k in ("id", "time", "version", "model", "left", "keys", "query",
                                    "shown", "committed", "signal", "prefixPicked")}
        item["pinyin"] = full_pinyin(row["query"])
        yield item


def mismatches(keys, word, table):
    """Use all readings of a character, including the union for a final initial."""
    offset, wrong = 0, []
    for i, ch in enumerate(word, 1):
        if offset >= len(keys):
            return "length"
        if ch.isascii():
            if ch != keys[offset]:
                wrong.append(i)
            offset += 1
        else:
            code = han_keys(keys[offset:offset+2])
            if not any(ch in chars for k, chars in table.items() if k.startswith(code)):
                wrong.append(i)
            offset += len(code)
    return wrong if offset == len(keys) else "length"

def replay(resources, keys, left, target):
    cfg = json.loads((resources / "joint.json").read_text())
    contexts = [left, ""] if left else [""]
    queries = "".join(f"{ctx}\t{keys}\n" for ctx in contexts)

    def run(flag):
        proc = subprocess.run([BUILD / "CursorCheck", resources, flag], input=queries,
                              text=True, capture_output=True, check=True)
        return [json.loads(line) for line in proc.stdout.splitlines()]

    result = {"model": cfg.get("model", "transduce-adapt"), "cases": [],
              "englishExact": keys in cfg["english"]}
    for ctx, first, scored in zip(contexts, run("--predict"), run("--scores"), strict=True):
        whole = [c for c in scored if not c["score"].get("boundary")]
        row = dict(left=ctx, firstRow=first, whole=[c["text"] for c in whole[:3]], count=len(whole))
        prefix = next((c for c in scored if c["score"].get("boundary")), None)
        if prefix:
            row["prefix"] = prefix
        if target:
            rank = next((i for i, c in enumerate(whole, 1) if c["text"] == target), None)
            row["wholeRank"] = rank
            if rank:
                row["score"] = whole[rank-1]["score"]
        result["cases"].append(row)
    if target:
        result["outsideModel"] = mismatches(keys, target, cfg["readings"])
    return result


def emit(record):
    print(json.dumps(record, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", help="小鹤双拼或本机事件 ID")
    parser.add_argument("--left", help="光标前文，默认使用事件原值")
    parser.add_argument("--target", help="推测的完整写法")
    parser.add_argument("--resources", type=Path, help="另一个模型的 Contents/Resources")
    parser.add_argument("--note", help="追加一条本机待查记录")
    views = parser.add_mutually_exclusive_group()
    views.add_argument("--recent", type=int, help="最近 N 次上屏")
    views.add_argument("--notes", type=int, help="最近 N 条待查记录")
    parser.add_argument("--signal", nargs="+", help="筛选上屏信号")
    args = parser.parse_args()
    if args.recent is not None or args.notes is not None:
        if args.query or args.note:
            parser.error("查看列表时请勿同时指定单条记录")
        rows = recent() if args.recent is not None else reversed(list(read(NOTES)))
        limit = args.recent if args.recent is not None else args.notes
        for row in rows:
            if limit <= 0:
                break
            if args.signal and row.get("observed", row).get("signal") not in args.signal:
                continue
            emit(row)
            limit -= 1
        return
    if not args.query:
        parser.error("请输入双拼、日志事件 ID 或 --recent N")
    observed = None
    if "-" in args.query:
        observed = next((row for row in recent() if row["id"] == args.query), None)
        if not observed:
            parser.error("没有找到该上屏记录")
    keys = observed["query"] if observed else "".join(args.query.lower().split())
    left = args.left if args.left is not None else (observed or {}).get("left", "")
    if not re.fullmatch("[a-z]{1,48}", keys) or any(c in left for c in "\n\r\t"):
        parser.error("需要 1–48 个拼音按键和单行前文")
    result = dict(keys=keys, left=left[-8:], pinyin=full_pinyin(keys))
    if observed:
        result["observed"] = observed
    if args.target:
        result["target"] = args.target
        result["wrongKeys"] = mismatches(keys, args.target, READ)
    resources = args.resources or (INSTALLED if INSTALLED.is_dir() else BUILD / "FlyCursor.app/Contents/Resources")
    try:
        result["replay"] = replay(resources, keys, result["left"], args.target)
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        result["unavailable"] = str(exc)
    if args.note:
        os.umask(0o077)
        OUT.mkdir(parents=True, exist_ok=True)
        result["recorded"] = datetime.now(timezone.utc).isoformat()
        result["note"] = args.note
        with NOTES.open("a", encoding="utf-8") as f:
            print(json.dumps(result, ensure_ascii=False), file=f)
    emit(result)


if __name__ == "__main__":
    main()
