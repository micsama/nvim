# 让公共词和个人词参与逐字打分

[本轮完整开发集](lccc-joint.md)选用 transduce-phrases-lccc 作为独立试打版。运行 `bash scripts/build.sh --phrase-trial` 生成 `build/小鹤词表试打.app`。切到 ABC 输入，先主动选一个词，再输入包含它的新句子。窗口使用独立的内存词表，不写输入日志，不注册系统输入源。退出后个人词清空。

## 每一步如何决定

1. [检索](../../training/model/joint_lexicon.py)只读取当前键串。沿用 Jieba 词频至少 10 的双字词并扩至三四字，共 94,207 条原始词条。允许重叠，末字可只打首键。每个码段先取最多 8 个公共词。个人词从本地读取，支持 2–12 字，按已有的衰减强度单独选取。两种来源都检查每个字的读音是否合法。
2. 词的首字可以提前得到整词证据。到续字时，当前路径必须已经输出匹配的词前缀。每步最多 8 条公共证据、2 条个人证据。复制英文和不在词表里的字保留原路径。
3. [PhraseEvidence](../../training/model/transduce.py)把按键编码和文字历史投影为 8 维，加上绝对词频、同码相对词频、个人强度、词首词尾、半码、长度、词内位置及原本的字和复制概率，共 18 维。经过 32 维隐层，为每个命中的合法动作预测分数修正。同一动作只取最强的一项。与原始分数一起归一化，再做束搜索。训练与搜索共用该模块，新增 5,769 个参数。
4. [原生引擎](../../ime/engine/Transducer.swift)与 [C 打分](../../ime/engine/Transducer.c)按相同顺序处理。原先的整串个人加分不重复叠加。整串个人词若掉出束，保留候选栏补选。模型内已经使用个人词的版本不再把排序结果写成无个人词的对照。
5. 训练使用原 direct-data 和 switch-data 的 393,503 个窗口，保留原来源及划分。仅在训练阶段用目标片段模拟曾经确认过的词，并混入同码替代词。有 15% 的窗口屏蔽所有中文证据。没有上传个人词、反馈日志或真实输入记录。推理检索不读答案。此模拟不能替代按时间顺序验证真实学习效果。

## 新词能否迁移到句中

使用既有 [lex-probe](lexicon.md) 的 62 条中文新词和 100 条同码干扰。对整组查询共用相同的临时词库，没有提供词在句中的位置。表中每行均使用同一套组合版权重。

| 加入方式 | 目标位置命中 / 62 | 整句首选 / 62 | 整句前三 / 62 | 同码干扰首选 / 100 |
|---|---:|---:|---:|---:|
| 保持原词表 | 18 | 10 | 23 | 69 |
| 临时加入公共词，词频 50 | 25 | 14 | 24 | 69 |
| 模拟个人词，强度 0.33 | 40 | 22 | 33 | 68 |
| 模拟个人词，强度 1.00 | 46 | 22 | 33 | 68 |

个人词在两档强度下都救回 13 个原先错误的整句，改错 1 个原先正确的整句，另在干扰组改错 1 个。增加强度后目标词命中继续上升，整句首选持平。优先看新句迁移和干扰，避免继续普遍抬高个人权重。公共词条不含中文词 ID 的专用嵌入。模型通过候选字、位置和上下文辨别词条。未来可增加下一字表示，增强同首字词的区分。

## Mac 验证

两个词表版本分别取 160 条开发回放和 5 条补充输入，原生完整前三及逐键显示首选均与 PyTorch 一致。临时个人词另测了学习、撤销、禁用、忘记与词库重载。组合版 AppKit 试打以 50 ms 间隔重放同一 14 键短句，交替使用有无前文，共 168 键。按键处理 P50 / P95 为 5.15 / 6.06 ms，包含窗口处理，不含系统输入源跨进程通信和显示器刷新。

## 复现

在 flytype 下运行。需要[基线训练输入](../RETRAIN.md)、已有的 adapt-lccc、Jieba 原表和已有新词探针。词表缓存与原有英文缓存使用同一个种子和窗口顺序。Mac 生成的 private/key-actions/joint-lexicon 只含公开数据派生文件，按相对路径同步至训练机。模型及运行产物留在本地。

```sh
# Mac
.venv/bin/python -m training.model.joint_lexicon
# CUDA
python -m training.model.transduce --phrases --lccc
for split in new dev joint-dev; do
    python -m training.eval.check_transduce transduce-phrases --lccc --device cuda --split "$split"
done
python -m training.eval.check_transduce transduce-phrases --lccc --device cuda --split joint-dev --no-phrases
# Mac 取回 transduce-phrases-lccc 权重后
bash scripts/build.sh --phrase-trial
# 若尚无当前版 CursorCheck，可运行 bash scripts/build.sh --check 编译并自检
# 每行依次给出词码、词、前文、完整按键
printf 'nihc\t你好\t\tnihcuijp\n' | build/CursorCheck build/小鹤词表试打.app/Contents/Resources --memory
python -m training.model.quant_transducer transduce-phrases-lccc
```

## 早期量化精度探针

后续已完成[原生 INT4、完整开发集和量化感知训练](int4.md)。以下保留早期小样本结果。

[精度工具](../../training/model/quant_transducer.py)将大矩阵按行内连续 64 个参数分组，对称量化，每组一个 FP16 比例。小矩阵、归一化、偏置等保留 FP32。先把量化值还原为浮点数，再由相同原生引擎解码，隔离舍入误差。表中的权重大小按打包值和比例计算，不含词表文件、程序和运行时缓存。

| phrases-lccc | 权重估算 MB | 中文 880 首选 / 前三 | 综合 1,040 首选 / 前三 | 首选变化 / 1,920 |
|---|---:|---:|---:|---:|
| FP32 | 100.21 | 601 / 732 | 671 / 832 | — |
| INT8 | 26.24 | 599 / 734 | 672 / 833 | 11 |
| INT4 | 13.79 | 611 / 728 | 674 / 824 | 161 |

INT4 首选净增 13 条，其中救回 40 条、改错 27 条，前三净少 12 条。尚不能认定 INT4 更准。下一步优先试 INT8 原生读取和矩阵乘法，再测 INT4 的分层混合精度。当前试打包仍是 FP32，这个实验没有测得压缩后的常驻内存或加速比。
