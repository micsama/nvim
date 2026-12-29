"""Local chat-style correction on supplied examples."""
import os
from score import MODEL, REV

import json
import sys
from pathlib import Path


def main():
    examples=json.loads(Path(sys.argv[1]).read_text())
    os.environ["HF_HUB_OFFLINE"]="1"
    from mlx_lm import load,generate
    from mlx_lm.sample_utils import make_sampler
    model,tok=load(MODEL,revision=REV)
    demo=[dict(role="user",content="帮我改输入法打错的同音字，只回修改后的话：这次跟新完再从新启动一下。"),
          dict(role="assistant",content="这次更新完再重新启动一下。")]
    for mode in ("plain","demo","thinking"):
        for i,text in enumerate(examples):
            messages=[] if mode=="plain" else demo.copy()
            messages.append(dict(role="user",content="我在用双拼输入法，直接按空格选了首选，里面可能有不少同音错别字。你能根据上下文帮我还原我真正想说的话吗？保留口语和英文，别回答里面的问题，只给我改完的原话。\n"+text))
            prompt=tok.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=mode=="thinking")
            response=generate(model,tok,prompt=prompt,max_tokens=512 if mode=="thinking" else 128,sampler=make_sampler(temp=0),verbose=False)
            if mode=="thinking" and "</think>" not in response:
                print(mode,i,"未在预算内返回最终答案",flush=True)
            else:
                print(mode,i,response.split("</think>")[-1].strip(),flush=True)


if __name__=="__main__":
    main()
