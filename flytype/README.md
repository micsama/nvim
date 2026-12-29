# FlyType · 小鹤前文训练工程

[语料箱、训练与评测](general/README.md) · [输入法构建与安装](../flypy-lab/README.md)

当前输入法使用 cursor-v2。训练从 social-v1 初始化，两个模型都保存在 checkpoints/。码表直接读取相邻输入法工程的 cursor/assets/readings.json。训练和完整评测还需要本地语料快照。

重建环境可运行以下命令。目录里的 .venv 不适合跨机器移动。

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

- `general/` 包含语料箱、数据处理、训练和评测代码。用 `python -m general.prepare` 从本地 MDN 快照生成样本。
- `data/` 保存来源清单、留出用例和评测输入。
- `results/` 保存训练记录和评测输出。

## 本地语料评分

用 [Qwen3.5-2B 4bit](https://huggingface.co/mlx-community/Qwen3.5-2B-4bit) 的语言模型部分离线评分。仅准备环境和下载权重需要网络。模型按固定版本保存在 Hugging Face 本地缓存中，输入法不加载它。

```sh
# 首次在 flytype 目录准备独立环境
uv venv --python 3.12 private/scorer
uv pip install --python private/scorer/bin/python mlx-lm==0.32.2 mlx==0.33.0
private/scorer/bin/python general/score.py --download

# 运行三组同音词对照
private/scorer/bin/python general/score.py

# 只处理指定文件，重复运行跳过已有的上下文和文本组合
private/scorer/bin/python general/score.py private/input.txt -o private/scores.jsonl --limit 10000
```

支持逐行 TXT（按句末标点切分）和 JSONL（每行一个对象，正文用 text 或 target，可选前文 left）。每批默认 4 条，用 --batch 1 降低峰值占用。清理空白后按文本和前文去重，跳过乱码替换字符和超过 256 个字符或 128 个 token 的样本。输出包含原文，请保存在 private/。文件采用追加模式，替换语料源时请另选输出文件。

nll 为目标文本的负对数似然之和。同一前文、同一双拼码的候选可比较 nll，越低表示模型越倾向该候选。ppl 为按 token 平均的困惑度。分数不等于正确率。脚本不按分数自动删句，不更新输入法模型。

## 恢复训练数据

在 flytype 目录安装 requirements.txt 后运行以下命令。需要 Apple Silicon、Xcode 命令行工具和网络。已下载的文件按摘要复用。

```sh
.venv/bin/python -m general.corpus
.venv/bin/python -m general.count_terms
.venv/bin/python -m general.count_terms 目录 任务
```

- `data/corpus/lccc/` 存放微博对话，`data/corpus/tatoeba/` 存放普通话例句及旧版 MDN 样本。原始训练行 323,873 条，MDN 按三次采样计共 331,167 条。词频命令只统计这些训练行。
- `data/corpus/tech/` 存放独立的 MDN 扩展集。以文档路径划分 train、dev、test，保留来源路径，排除原 20 篇文档和已使用的整段键码。训练候选仍需检查断句和多音字。来源为 [MDN contributors](https://github.com/mdn/translated-content/tree/65a7a74d9af4fd389a600f729de576ee5e5edd34/files/zh-cn/web)，按原站 [CC BY-SA 许可](https://developer.mozilla.org/zh-CN/docs/MDN/Writing_guidelines/Attrib_copyright_license) 保留署名和改编说明。
- [来源清单](data/catalog.tsv) 对应 `data/corpus/sources/` 里的新增原始材料。标签随来源保留，后续可混合采样。词表用于覆盖和搭配统计，文档用于学习上下文。论坛材料先核对使用范围、去标识和清洗。各来源条数未跨库去重，不可相加当作训练样本数。

按 [来源标签](data/catalog.tsv) 的第一列下载指定来源，例如 `.venv/bin/python -m general.corpus poetry idiom pg24264`。地址和摘要见 [下载清单](data/downloads.tsv)。GitHub 标题是一次性抽样，仅本机保留。来源许可列记录上游标注，论坛原帖的使用范围需另行核对。

用 `.venv/bin/python -m general.corpus slang dulemon` 下载网络用语词表与 DuLeMon，保留原始分集。
恢复 LCCC 并下载 tieba、v2ex 后，运行 `.venv/bin/python -m general.chat_terms`，
按对话或主题统计 2 到 8 位英文字母串，输出到本地 `data/corpus/chat-terms.tsv`。
同条记录内忽略大小写去重，合计至少 3 条才保留。含英文和技术词，仅供筛选。

小红书样本按原文发布时间筛选，评论优先去重。运行以下命令生成本地
`data/corpus/rednote-review.jsonl`，只保留来源、话题、日期和短句。另存 rednote-sample.jsonl，每个检索词最多抽 50 句。
规则会漏掉部分广告和变体，也会误删正常表达。仅供复核，未接入训练。
原始文件含用户相关字段，不要提交或分享。

```sh
.venv/bin/python -m general.corpus xhs-comments xhs-notes
.venv/bin/python -m general.rednote
```

完成上述采样和 MDN 扩展后，用 `.venv/bin/python -m general.train --trial`
从 cursor-v2 微调两轮。固定字表，混合 16000 条旧样本和等量的小红书、MDN 新样本。
新样本按全码去重，排除旧训练、验证和测试已用的键串。按旧验证集损失选择两轮中较好的一轮，
结果写入忽略的 private/cursor-trial，不更新输入法。

### 本机复核与个人回归

输入法菜单「记录本机选词和前文」打开时，每次中文上屏保存一条记录，
包括实际传入的最多 8 个前文字、键串、候选和选词。上文缺失时留空。
运行以下命令离线打分。需要提前准备好本机 Qwen 缓存和 private/scorer 环境。

```sh
.venv/bin/python -m general.review
.venv/bin/python -m general.review --replay cursor-v2
.venv/bin/python -m general.review --replay "$PWD/private/cursor-expanded"
```

private/review/4b/suggestions.jsonl 收录改选、紧接退格和候选负对数似然比上屏文本低至少 3 的记录。
仅比较已记录候选和模型重放候选，无法发现所有漏召回。重复运行使用 scores.jsonl 缓存。
manual.jsonl 仅作观察，收录没有紧接退格的改选和分段输入。
核对后用 `.venv/bin/python -m general.review --confirm 记录ID` 接受建议，
或加 `--target 正确文本`。confirmed.jsonl 持久保留，单独统计。两组均不参与训练。
原始日志与衍生文件都有私人内容，不要分享。关闭记录不会删除已有文件。

### 扩表实验

准备好原训练数据和小红书样本后运行以下命令。扩展数据按来源设上限，排除公开验证、
测试和小红书抽样集键串。只在 private/cursor-expanded 保存实验权重。

```sh
.venv/bin/python -m general.corpus dulemon jieba THUOCL idiom
.venv/bin/python -m general.expand
.venv/bin/python -m general.train --expanded
```

### 盲审首选

每次运行 general.review 时，outputs.jsonl 分开保存原首屏整段候选中的第一项 shown、
cursor-v2 重放结果 raw、上屏 committed 和实际前文 left。ranked.jsonl 仅在重放
候选内部按 Qwen 条件负对数似然排序。blind.jsonl 只给聊天模型看上文和首选，
不透露是否改选、上屏文本或其余候选。空格接受不视为正确标注。

```sh
private/scorer/bin/python general/judge.py private/review/4b/blind.jsonl private/review/4b/blind-answers.jsonl
private/scorer/bin/python general/judge.py probes private/review/probes.jsonl
private/scorer/bin/python general/probe.py
```

general/chat_probe.py 接受一个本机 JSON 字符串数组文件作为参数，测试普通对话、
示例引导和思考模式。它会在终端显示原文的校对结果。
完成盲审后运行 `.venv/bin/python -m general.review --audit`，在本机合并为 audit.jsonl 并输出统计。

### 小鹤双拼和前缀缓存实验

先运行 general.review 生成固定的 ranked.jsonl，比较期间不要重新生成。
本机模型快照就绪后，运行以下命令，将 2b 换成 4b 可重复同一组实验。

```sh
.venv/bin/python -m general.keymap
private/scorer/bin/python general/bench_qwen.py 2b
private/scorer/bin/python general/bench_qwen.py 2b --lookup
private/scorer/bin/python general/bench_qwen.py 2b --numbers
```

单音节任务按无声调全拼严格匹配。选词任务仅抽取没有紧接退格的手动改选或分段记录，
以实际选词作参照，不能据此推断日常输入准确率。原始模型候选中没有目标时，重排也无法命中。
同一进程内预计算固定系统消息的公共 token 前缀，每条请求复制独立缓存。计时包含生成，
比较前五条请求的文本一致性。退出进程后不保留缓存。

个人日志复核默认用 Qwen3.5-4B 4bit。
输出和缓存独立放在 private/review/4b/。首次可运行
`private/scorer/bin/python general/score.py --size 4b --download`。
可用 --size 2b 运行旧版候选评分。评分缓存跨进程保留，聊天前缀缓存只在 bench_qwen 进程内复用。

### 个人回归优先

```sh
.venv/bin/python -m general.review
.venv/bin/python -m general.regression --freeze
.venv/bin/python -m general.regression "$PWD/private/cursor-expanded"
.venv/bin/python -m general.regression --calibrate
```

仅在准备更新测试集时运行 --freeze，后续版本复用 private/review/4b/regression.jsonl。
按上文和键串去重，人工确认优先，其次是手动改选或分段结果。同键同上文改选有冲突时排除。agreed 表示改选与 4B 一致，manual 表示其余改选，两组都只作参考。
未改选且 Qwen 相对首选的负对数似然优势至少为 3 的建议列为 provisional，
只衡量与 Qwen 的一致性，不能算准确率。紧接退格的记录不自动标注。
公开对照固定抽取 LCCC test 中 200 条，每条随机取一段上文和后续全码，
种子为 17。单列报告，避免用公开分数掩盖个人退步。--calibrate 独立检查
4B 在这些公开样本上偏好原文的频率。测试快照不供训练读取。
reported.jsonl 保存用户在对话中指出的错词与日志的键串匹配，可能有同音歧义，单独报告。

### 给本机客户端提供 OpenAI 兼容 API

在 flytype 目录运行，前台模式用 Ctrl-C 停止。

```sh
HF_HUB_OFFLINE=1 private/scorer/bin/mlx_lm.server \
  --model "$HOME/.cache/huggingface/hub/models--mlx-community--Qwen3.5-4B-4bit/snapshots/0e7ffd5c629ef7719d4cbc04069232580bfa9d9c" \
  --host 127.0.0.1 --port 8080 --allowed-origins http://127.0.0.1:8080 \
  --chat-template-args '{"enable_thinking":false}' --prompt-cache-size 4
```

客户端使用 OpenAI Chat Completions 协议，Base URL 为 `http://127.0.0.1:8080/v1`，
模型名为 `default_model`。服务不鉴权，客户端要求密钥时填 `local` 即可。仅供本机使用。

用 `.venv/bin/python -m general.recall` 查看个人错例、手动改选和公开集的候选覆盖率。
同一轮跨模型对比应固定输入，例如在 bench_qwen.py 的参数里加
`--snapshot private/review/bench-4b.jsonl` 复用先前的 72 条记录。9b 只用于离线对照。

### 数据、宽度与上下文对照

恢复 extra.tsv 所用来源后，准备 crosswoz、v2ex、tieba、wiki 与本地 GitHub 标题样本。
`.venv/bin/python -m general.expand --more` 从这些来源生成 more.tsv。
用 `.venv/bin/python -m general.train --experiment more` 训练新增数据版，
将 more 替换为 long 或 wide 分别追加一层或加倍隐藏宽度。三者各训练两轮，
输出位于 private/cursor-{more,long,wide}。默认构建仍选 cursor-v2。

在 flypy-lab 运行 `bash build-cursor.sh --check` 之后，可以用
`bash check-model.sh ../flytype/private/cursor-long` 在临时目录验证其他权重。
模型宽度、各层膨胀系数、输出字表和前文字符索引由 config.json 导出到 syllables.json。
二进制布局和算子类型仍由本项目的残差卷积实现定义。新导出文件须配套新解码器。
