"""Blind correction with and without deterministic full pinyin, local only."""
import json
import argparse
import os
from pathlib import Path
from bench_qwen import OUT, MODELS, load, run


def read(path):
    return [json.loads(line) for line in path.open()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blind", choices=MODELS)
    args = parser.parse_args()
    os.umask(0o077)
    table = json.loads((OUT/"pinyin.json").read_text())
    log = Path.home()/"Library/Application Support/FlypyLab/Feedback/ime.jsonl"
    events = {e["id"]:e for e in read(log) if e.get("picks")}
    rows = []
    for group in ("confirmed","reported"):
        for r in read(OUT/"4b"/(group+".jsonl")):
            e = events.get(r.get("id"))
            keys = r["keys"]
            if not e or len(keys)%2 or len(e["picks"])!=1:
                continue
            p = e["picks"][0]
            if p["query"]!=keys or not p["top"]:
                continue
            phonetic = " ".join(table[keys[i:i+2]] for i in range(0,len(keys),2))
            rows.append(dict(**r, group=group, first=p["top"][0], pinyin=phonetic))
    system = "校对输入法首选，依据上文和可用读音纠正同音错字。保留正确内容，允许诗词、人名和技术术语。只输出校对后的首选，字数不变，不输出上文或解释。"
    tasks = []
    for r in rows:
        prompt = f'上文：{r["left"]}\n首选：{r["first"]}'
        tasks.extend([prompt, prompt+"\n全拼："+r["pinyin"]])
    if args.blind:
        system = "根据无声调拼音还原中文。每个音节对应一个汉字，按原顺序。可能涉及技术、口语、文学、成语、诗词和人名。只输出拼音对应的汉字，不重复上文，不解释。"
        tasks = [f'上文：{r["left"]}\n拼音：{r["pinyin"]}\n汉字：' for r in rows]
    name, rev = MODELS[args.blind or "4b"]
    model, tok = load(name, revision=rev)
    answers = run(model,tok,system,tasks)
    if args.blind:
        print(args.blind,len(rows),sum(r["target"]==a for r,a in zip(rows,answers)))
        with (OUT/f"blind-pinyin-{args.blind}.jsonl").open("w") as f:
            for r,a in zip(rows,answers):
                print(json.dumps(dict(r,answer=a),ensure_ascii=False),file=f)
        return
    with (OUT/"4b/pinyin-probe.jsonl").open("w") as out:
        for r,a,b in zip(rows,answers[::2],answers[1::2]):
            r.update(plain=a, phonetic=b)
            print(json.dumps(r,ensure_ascii=False),file=out)
    for group in ("confirmed","reported"):
        part = [r for r in rows if r["group"]==group]
        print(group,len(part),{k:sum(r[k]==r["target"] for r in part) for k in ("first","plain","phonetic")})


if __name__ == "__main__":
    main()
