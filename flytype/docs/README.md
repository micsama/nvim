# 小鹤前文 · 文档

[安装与使用](../README.md)

## 当前工作
- [下一步与验收](TASKS.md)
- [改进方案](PLAN.md)
- [乙方案下一步架构方向](REDESIGN.md)
- [待清理清单](CLEANUP.md)

## 乙方案（联合模型）
- [架构评估](ARCHITECTURE.md)、[架构图](architecture.html)
- [从按键到文字的端到端蓝图](END_TO_END.md)
- [乙方案如何读词表](LEXICON.md)
- [跨机复训与 INT4 试打](RETRAIN.md)

## 训练、评测与排错
- [训练与评测](TRAINING.md)
- [错例排查工具](BADCASE.md)

## 实验报告（`results/`）

结果数据（json、log）仍在仓库的 `results/` 下，这里只放报告。

**乙 · 联合模型**
- [按键与文字历史联合生成](results/transduce.md)
- [乙的下一轮实验](results/lccc-joint.md)
- [公共词和个人词参与逐字打分](results/joint-phrases.md)
- [INT4 联合模型](results/int4.md)

**乙 · 早期路线**
- [逐轮试打](results/denoise.md)、[端到端整句训练](results/e2e.md)
- [整词评分与前文搭配](results/span.md)、[前文训练和候选排序](results/switch.md)
- [端到端词表实验](results/lexicon.md)、[后续按键会改变多少选择](results/lookahead.md)
- [本地 Qwen 辅助复核与蒸馏](results/teacher.md)

**甲与对照**
- [甲与并行乙的同输入回放](results/compare-ab.md)
- [公开输入小样本回放](results/dialogue.md)
- [日常输入和词句对照](results/scale.md)
- [现代中文平均模型的 4 位权重精度](results/quantization.md)
- [社区数据、联合解码和混输试打](results/community.md)

**评测集**
- [固定评测集 v1](results/benchmark-v1.md)
- [中英混打评测 v1](results/mixed-v1.md)
