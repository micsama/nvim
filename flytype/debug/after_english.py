"""英文前文后接 1～2 个字的首选率。

从留出的技术和对话开发集里取中文句子，在切点前插一个常见英文词，比较插词前后
接下来 1～2 个字的首选。需要先运行 scripts/build.sh 生成 build/CursorCheck。

用法：python debug/after_english.py <Resources 目录> [条数，默认 600]
"""
import json, random, subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
res, total = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 600
words = "agent codex github docker python api bug commit prompt token model nvim readme json claude git mac linux cpu gpu ui app sdk wifi ok".split()
rows = []
for line in (root/"data/corpus/tech/dev.jsonl").open():
    r = json.loads(line); rows.append((r["text"], r["keys"]))
for line in (root/"data/corpus/lccc/dev.tsv").open():
    _, k, t = line.rstrip("\n").split("\t"); rows.append((t, k))
rng = random.Random(7); rng.shuffle(rows)
cases = []
for text, keys in rows:
    if len(text) < 4 or len(keys) != 2*len(text) or not all(c >= "\u4e00" for c in text): continue
    n = rng.choice([1, 1, 2]); i = rng.randrange(2, len(text)-n+1)
    w = rng.choice(words)
    cases.append((text[:i], w, keys[2*i:2*i+2*n], text[i:i+n]))
    if len(cases) == total: break
def run(lefts):
    inp = "".join(f"{l}\t{k}\n" for l, (_, _, k, _) in zip(lefts, cases))
    out = subprocess.run([str(root/"build/CursorCheck"), res, "--predict"], input=inp, capture_output=True, text=True, timeout=1200).stdout.splitlines()
    return [json.loads(o) for o in out]
plain = run([c[0] for c in cases]); eng = run([c[0]+c[1] for c in cases])
for n in (1, 2):
    idx = [j for j, c in enumerate(cases) if len(c[3]) == n]
    a = sum(plain[j][0] == cases[j][3] for j in idx); b = sum(eng[j][0] == cases[j][3] for j in idx)
    ascii_ = sum(any(ch.isascii() and ch.isalpha() for ch in eng[j][0]) for j in idx)
    print(f"{n} 字  {len(idx)} 条  无英文前文 {a}  有英文前文 {b}  首选含字母 {ascii_}")
bad = [j for j in range(len(cases)) if eng[j][0] != cases[j][3] and plain[j][0] == cases[j][3]][:8]
for j in bad: print("  ", cases[j][0][-4:]+cases[j][1], cases[j][2], "→", eng[j][0], "应为", cases[j][3])
