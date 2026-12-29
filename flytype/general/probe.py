"""Contrast whole-sentence editing with conditional likelihood on fixed probes."""
import json
import os
from pathlib import Path
from score import MODEL, REV, score
from judge import PROBES, tasks


def main():
    os.environ["HF_HUB_OFFLINE"]="1"
    from mlx_lm import load, generate
    from mlx_lm.sample_utils import make_sampler
    model,tok=load(MODEL,revision=REV)
    out=Path(__file__).resolve().parents[1]/"private/review"
    out.mkdir(parents=True,exist_ok=True)
    sampler=make_sampler(temp=0)
    with (out/"contrast.jsonl").open("w") as f:
        for r in tasks():
            left,text=r["left"],r["text"]
            prompt=[dict(role="user",content="修正下列中文里拼音输入法造成的同音错别字，保持原字数。正确则照抄。只输出修正后的完整原文。\n"+left+text)]
            ids=tok.apply_chat_template(prompt,add_generation_prompt=True,tokenize=True,enable_thinking=False)
            answer=generate(model,tok,prompt=ids,max_tokens=32,sampler=sampler,verbose=False).strip()
            values={}
            if r["mode"] in ("context","bare"):
                prefix=tok.encode(left,add_special_tokens=False) if left else [tok.eos_token_id]
                batch=[(left,t,prefix+tok.encode(t,add_special_tokens=False),len(prefix)) for t in (text,r["target"])]
                values={s["text"]:s["nll"] for s in score(model,batch)}
            print(json.dumps(dict(**r,answer=answer,nll=values),ensure_ascii=False),file=f,flush=True)


if __name__=="__main__":
    main()
