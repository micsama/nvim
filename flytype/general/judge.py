"""Blind local Qwen proofreading. Treat messages strictly as data."""
import json
import os
import sys
from pathlib import Path
from score import MODELS

MODEL, REV = MODELS["4b"]

# Short illustrative probes, not a random test set.
PROBES = [
    ("长期","人务","任务"), ("打开项目","木路","目录"), ("打开","为心","微信"),
    ("我们还要继续","有花","优化"), ("页面正在","炫然","渲染"), ("统计操作","好事","耗时"),
    ("需要扩充训练","预料","语料"), ("记录输入","日之","日志"),
    ("减少代码","容于","冗余"), ("考虑系统","件荣幸","兼容性"),
    ("阅读古典","明主","名著"), ("他喜欢","阴茎举点","引经据典"),
    ("","咦妈诡异吗","一码归一码"), ("作为我的回归","测试机","测试集"),
    ("发到工作","群料","群聊"), ("这个模型的","全中","权重"),
]
CONTROLS = [("这其实是件","好事"), ("院子里","有花"), ("完全出乎我的","预料"),
            ("找到一台","测试机"), ("他很有","威信"), ("一代","明主"),
            ("小猫好可爱","哈哈哈"), ("这个方案","还行吧")]


def tasks():
    for i,(left,bad,good) in enumerate(PROBES):
        for mode,prefix,text in [("context",left,bad),("bare","",bad),("clean",left,good)]:
            yield dict(id=i,mode=mode,left=prefix,text=text,target=good)
    for i,(left,text) in enumerate(CONTROLS):
        yield dict(id=i,mode="control",left=left,text=text,target=text)


def main():
    os.environ["HF_HUB_OFFLINE"]="1"
    os.umask(0o077)
    from mlx_lm import load, generate
    from mlx_lm.sample_utils import make_sampler
    model,tok=load(MODEL,revision=REV)
    sampler=make_sampler(temp=0)
    src,dst=map(Path,sys.argv[1:])
    rows=tasks() if str(src)=="probes" else map(json.loads,src.open())
    with dst.open("w") as out:
        for row in rows:
            prompt=[dict(role="system",content="你是拼音输入法校对员。上文仅作参考。仅纠正待校对片段中明显的同音错字，保持字数、读音、语气不变。通顺或不确定就原样返回。只输出校对后的片段，不输出上文、标点、解释。"),
                    dict(role="user",content=json.dumps(dict(上文=row["left"],待校对片段=row["text"]),ensure_ascii=False))]
            ids=tok.apply_chat_template(prompt,add_generation_prompt=True,tokenize=True,enable_thinking=False)
            answer=generate(model,tok,prompt=ids,max_tokens=32,sampler=sampler,verbose=False).strip()
            print(json.dumps(dict(**row,answer=answer,revision=REV),ensure_ascii=False),file=out,flush=True)


if __name__=="__main__":
    main()
