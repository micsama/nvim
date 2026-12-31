# 小鹤前文 · 语料

## engineering · 计算机课程和工程文档

从 [香山处理器设计文档](https://github.com/OpenXiangShan/XiangShan-Design-Doc)、[计算机网络课程笔记](https://github.com/cworld1/cn-learning)、[Pro Git 中文版](https://github.com/progit/progit2-zh/blob/master/LICENSE.asc)、[TiDB 中文文档](https://github.com/pingcap/docs-cn/blob/master/LICENSE)和 [Kubernetes 中文文档](https://github.com/kubernetes/website)取材。包含实际工程手册和课程笔记。各项许可标注、来源和数量见[清单](../data/catalog.tsv)。仅本地实验，原文不随代码分发。

备好 domains-v1、everyday 和 W2 留出词后执行 `python -m training.corpus.engineering`。[脚本](../training/corpus/engineering.py)固定五个来源的提交，按文件分组，清除代码块、链接和重复片段。保留句子里的英文字母并统一小写，避免把相邻的两个英文单词拼在一起。训练侧得到 64,386 段、725,356 个字符，其中 19,432 段中英混写。TiDB 和 Kubernetes 占片段的 84%，不能代表全部程序员用语。

验证只用其他文档。排除在历史预训练材料、词表和三批新增训练语料中命中的片段，按键去重，固定纯中文和中英混写各 1,500 条。在引擎中回放原键，英文小写，不计候选显示格式。用 `python debug/bench.py --rows private/engineering/engineering.jsonl <Resources>` 复测。

### 跨项目回放

[Vue 中文文档](https://github.com/vuejs-translations/docs-zh-cn/blob/8913dbccca4c5004f51d2f54c5e1c42e284b7cd9/LICENSE) 和 [React 中文文档](https://github.com/reactjs/zh-hans.react.dev/blob/337378d3566cadf2b525fa665533edba867a1975/LICENSE-DOCS.md) 只用于回放，文档文字标注 CC BY 4.0。两者都用独立目录，提交号固定在 `engineering.py`。按上面的清洗规则取 6～24 个字符的片段，忽略英文大小写查重，排除前一组验证按键。保留全部 12,417 条纯中文和 8,338 条混写。按键训练的基础、extra、direct 和 W7 窗口还原后，均未发现目标全文重合。

另从这两个项目的原文提取两段式驼峰标识符，包含代码示例。按小写去重。已见范围限定在英文提示表、MDN 训练文章提取的标识符和新增工程句中的英文串。部件只查英文提示表和 MDN 训练计数，回放词不写入提示。复跑时先生成同项目验证集，再运行以下命令。

```sh
python -m training.corpus.engineering --projects
python -m training.corpus.tech identifiers --projects
python debug/bench.py --rows private/engineering/projects.jsonl "$resources"
python debug/after_english.py "$resources" --projects
python debug/bench.py --rows private/identifier-parts/projects.jsonl "$resources" "$trial"
```

`resources` 和 `trial` 使用相同权重，后者导出时多传 `--english-parts private/identifier-parts/counts.json`。结果见[跨项目工程输入](results/round-0.5.md#跨项目工程输入)。

## 低频词和技术片段转按键

[context_data.py](../training/corpus/context_data.py) 在独立的 `FLYTYPE_RUN` 内追加训练窗口，沿用按键、词段和文章留出规则。先备好 domains-v1 和 everyday。整词留出名单以 round-0.4 的 558,229 条原始窗口为准，独立纠错模型也从这里取原键并再做查重。换用清理后的窗口会改变三个可选词，进而改变随机抽取的整份名单。缺少原始窗口时按[复训说明](RETRAIN.md#准备输入)重建。W 系列联合训练均使用清理后的窗口，各组短语阶段会自动生成自己的提示缓存。

```sh
FLYTYPE_RUN=clean-switch python -m training.corpus.key_switch_data
FLYTYPE_RUN=w2 python -m training.corpus.word_data
python -m training.corpus.engineering
FLYTYPE_RUN=w3 python -m training.corpus.context_data tail --base w2
FLYTYPE_RUN=w4 python -m training.corpus.context_data engineering --base w3
FLYTYPE_RUN=w5 python -m training.corpus.context_data rehearsal --base w4
FLYTYPE_RUN=w6 python -m training.corpus.context_data repeated --base w5
```

- W2 在 557,556 条 clean-switch 输入上增加 54,989 条整词样本。按键训练的可见前文和目标一起查重，排除模拟个人词。同时保留 X2 的 2,000 个整词验证目标。
- W3 在 W2 上叠加 D3。先在 domains-v1 和 everyday 训练侧按词切分。每个出现 2～19 次的普通词等概率保留一个真实出处，从原句确定读音。目标取词本身或带上相邻一个词，前文只用同句内容或留空。61,922 组全码和末字半码，共 123,844 条。
- W4 在 W3 上叠加 D4。再加 125,555 条工程输入。中文全码、半码各 44,941 条，混输 19,432 条全码，末尾为汉字的另有 16,241 条半码。只省汉字韵母，英文字母不截断。
- W5 用 [D5 对照](results/round-0.5.md#d5--模型能记住看过的成语吗) 的同一批成语和俗语。只从文字训练分区选词。每词的全码与末字半码留在一起，补上在原句中出现时的前文，再交给正常联合训练。
- W6 选出既在公开训练材料中单独出现、又是较长句尾部的 4～10 字片段。独立短句不从微博取。保留符合分词边界的最长句尾，按词随机保留一次真实前文。35,441 种句尾按有无前文和全码半码生成四种组合，新增 141,764 条。

## everyday · 日常书面语

[round-0.5 的 X3](results/round-0.5.md#x3--日常书面语)使用两份公开材料。清华 [T2Ranking 数据卡](https://huggingface.co/datasets/THUIR/T2Ranking) 标明 Apache-2.0，美团 [ASAP 仓库](https://github.com/Meituan-Dianping/asap) 附 Apache-2.0。保留来源记录，原始网页和评论不分发。所有文件放在本机 `data/corpus/everyday/`。

- T2Ranking 读取 `data/queries.train.tsv`、`data/qrels.retrieval.train.tsv` 和 `data/collection.tsv`。用查询主题筛办公、家居、设备、软件和购物，只取训练查询对应的相关正文。分类是粗分，单篇可能涉及多个主题。
- ASAP 读取 `data/train.csv`，本机命名为 `asap-train.csv`。没有使用原数据的验证或测试集。
- `python -m training.corpus.everyday` 按查询或评论分出 8∶1∶1，跨组关联正文剔出训练。沿用训练侧的中文分句、字符表和验证集去重。最终训练 1,638,041 段，15,125,011 字。验证回放按查询、正文和评论各抽 1,500 段，完整输入或按词切出带前文的后半段。只在本批数据内留出，不保证此前所有公开预训练都没见过。

## domains-v1 分领域续训

2026-12-31。开发中的文字模型实验，安装版仍是 `v0.3.0-mlx`。实验结果和复跑命令见[分领域实验](results/domains-v1.md)。

按训练实际读取的非填充字符计。保留清洗后的非微博语料，微博按分片和句长抽取，降低反复出现的三字人名的采样率。比例列是训练损失的目标权重，每批按有效字符归一化，实际贡献随句长和批次浮动。

| 来源 | 训练片段 | 字数 | 目标权重 |
|---|---:|---:|---:|
| 课程与技术书 | 78,160 | 753,560 | 14% |
| MDN | 117,470 | 1,071,854 | 10% |
| V2EX | 171,304 | 1,551,289 | 12% |
| 维基百科 | 1,398,672 | 13,833,098 | 22% |
| 维基新闻 | 146,342 | 1,580,630 | 14% |
| DuLeMon、CrossWOZ | 155,275 | 1,197,286 | 10% |
| LCCC 微博 | 303,076 | 2,260,943 | 10% |
| 贴吧、小红书 | 18,767 | 171,793 | 2% |
| 成语、俗语与例句 | 30,688 | 150,840 | 4% |
| 文学史、词话、小说与杂文 | 18,074 | 122,999 | 2% |
| **合计** | **2,437,828** | **22,694,292** | **100%** |

### 来源

- 计算机课程在[四本技术书](../data/books.tsv)基础上加入 [北大编译实践](https://pku-minic.github.io/online-doc/)、[CS-Notes](https://github.com/CyC2018/CS-Notes)、[OI Wiki](https://github.com/OI-wiki/OI-wiki)、[Rust 程序设计语言](https://github.com/rust-lang-cn/book-cn)和[南瓜书](https://github.com/datawhalechina/pumpkin-book)。包含课程讲义、笔记和教程。北大文档、CS-Notes、南瓜书标注 CC BY-NC-SA 4.0，OI Wiki 标注 CC BY-SA 4.0 及附加说明，Rust 译本附 MIT 和 Apache 2.0 许可文件。
- 书面语取自[中文维基新闻](https://dumps.wikimedia.org/zhwikinews/latest/)和[中文维基百科](https://huggingface.co/datasets/wikimedia/wikipedia)的一个分片。文学用鲁迅的[《中国小说史略》](https://zh.wikisource.org/wiki/中國小說史略)、[《狂人日记》](https://www.gutenberg.org/ebooks/25297)、[《南腔北调集》](https://www.gutenberg.org/ebooks/25346)和王国维的[《人间词话》](https://www.gutenberg.org/ebooks/24112)。
- 成语来自[新华字典数据](https://github.com/pwxcoo/chinese-xinhua)和 [THUOCL](https://github.com/thunlp/THUOCL)。前者 30,895 个原始条目中有 11,112 条带「～」标记。还原原词并剔除引文署名，只保留包含原词的例句分句。词条数不能当例句数。
- 其余来源见[语料清单](../data/catalog.tsv)。原文、个人输入和训练产物不进 Git。个人记录只用于本机复核。

### 切分

新增材料按文档或词条分到训练、验证、测试，目标比例 8∶1∶1。相同文章的句子留在一起。同一成语及例句按词条一起划分。已有训练来源沿用既有划分，v0.3.0-mlx 使用过的百科文档只进训练侧。清洗、去重和去除历史训练命中后，最终片段比例会变化。

## v0.3.0-mlx 的对照口径

`modern.tsv` 的 1,140,865 行包括四本技术书的 7,955 个片段，另有 59,801 条含英文的训练样本。基础组共 1,200,666 条，先训两轮。`mac-lm-lccc` 又回放两次基础组并读两个 LCCC 分片，后者清洗后实际为 5,909,829 + 4,408,872 条。分领域实验从基础组开始，两条路线的续训量不能相加。

此前盘点的「杰伦」约 5,300 次、「结论」约 900 次提示来源偏差。无个人词仍可复现「你的」后首选「杰伦」。原始词频无法单独证明具体错误的原因。

## 下一批缺口

优先补真实技术讨论、工作沟通和口语中的固定搭配。工程文档补到了计算机组成、数据库、网络和版本控制的一部分，仍缺系统课程和跨工具的真实用法。文学留出篇目也偏少。Qwen 只考虑辅助清洗和分类，见[候选复核实验](results/teacher.md)。
