# 整句解码对照

[离线交互图](../../flypy-lab/docs/architecture.html) · [原始候选](../results/refined.json) · [码串与答案](cases.tsv)

这轮固定 32 句另写的日常句子和 96 句 MDN 技术片段。原反馈中的 24 句没有原文，不能把两次分数直接换算。技术组从 test 划分中过滤出 5 至 14 字的纯汉语片段，按键码 SHA-256 排序取前 96 句。日常组没有完整键码与 train、dev 重复。原始 MDN 语料由 MDN contributors 提供，来源见[文档表](../data/sources.tsv)，切段、转码后的数据沿用 [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/)。这不是新的盲测集。技术组和训练材料主题接近，频繁短语可能重合。

每列显示首选完全正确数和前 9 项中完全命中数。纯中文、无错键、无前文、无用户词。语义模型的预训练材料未核查重合。原始 Tiny 只有一个结果。空结果也计为错误。

| 路径 | 日常 / 32 | 技术 / 96 |
|---|---:|---:|
| 0.1.3 与 0.1.4 基础解码 | 23 / 23 | 43 / 43 |
| 上述版本开启现有局部排序 | 23 / 23 | 43 / 43 |
| Tiny FP16 | 1 / 1 | 28 / 28 |
| Tiny FP16 加码表约束 | 1 / 7 | 29 / 51 |
| 自训练字级语言模型 | 2 / 7 | 37 / 50 |
| BypBERT 双向改写 | 18 / 26 | 46 / 61 |

- 基础解码使用现有 Rime 配置及额外词条。日常和技术样本中没有任何一条首页因局部排序而变化。当前 Swift 解码器仍是试打版主路径。
- Tiny 加约束版强制每两键出一字。一次前向计算全部位置的分数，在每个音节的第二键上筛选同音字，累加并保留 9 条。各位置分数不随分支变化，不能刻画候选字之间的新依赖。
- 字级模型只用 MDN 训练部分的连续汉字，不看键码，3 层、宽 128、828,928 参数。10 轮取 dev 损失最低的第 2 轮，FP32 权重保存到 checkpoints/char-lm/char.safetensors。每步先算全字表对数概率，再限制到音节允许的字，累加保留 9 条。支持前文和回删，缓存每个前缀的搜索结果，尚未做 KV 缓存。893 字训练字表仅能完整覆盖 15 条日常和 85 条技术样本。无法扩展时返回空列表，有 1 条技术样本触发。
- 双向改写用已下载的第三方 BypBERT，把当前第一个完整输出的每个位置分别遮住，在一批中独立打分，仅保留同音字。统一给予原字 10 倍先验，未按句子定制。前 9 项可覆盖更多答案，但日常组有 5 条正确首选被改错。逐位置遮盖会增加计算量，这个实验没有接入按键流程。
- 这些原型不能替代现有输入法的英文、未完成键、错键与生僻字路径。下一次引入日常语料后应留出新的独立测试集，同时检查首选、候选召回、误改、端到端尾延迟。

## 本机复现

从 flytype 目录执行。要求同级 flypy-lab 已构建、当前 Tiny 权重就绪且 MLX 可访问 Metal。013.tsv 是升级前存档，014.tsv 是新版本空前文快照。网页渲染脚本会核对两份快照。

```sh
.venv/bin/python -m sentence.fixtures > sentence/cases.tsv
# 014.tsv 是历史存档。当前引擎请另存
bash ../flypy-lab/sentence-probe.sh > results/016.tsv
.venv/bin/python -m sentence.lm
.venv/bin/python -m sentence.compare
PYTHONPATH=../flypy-lab/src .venv/bin/python -m sentence.refine > results/refine.txt
.venv/bin/python ../flypy-lab/docs/render.py
```
