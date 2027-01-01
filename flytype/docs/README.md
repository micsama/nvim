# 小鹤前文 · 文档

[安装与使用](../README.md) · [构建 v0.4.0-rc1](RETRAIN.md#构建-v040-rc1) · [构建 W2 CUDA](RETRAIN.md#分阶段训练与导出)。2027-01-01，M4 Pro 已构建候选包，仍使用 v0.3.0-mlx。M1 Pro 使用 W2 CUDA。

> 2026-12-31 重组目录：代码分成 `ime/`、`training/`、`debug/`、`scripts/`，甲和早期实验的代码已删除。存档文档和早期报告里的 `general/`、`cursor/`、`app/` 路径及命令，以 Git 标签 `flytype/pre-restructure` 为准。

## 现状
- [W2 整词试打与语境训练](results/w2-context-words.md) 对比 M1 Pro 的前缀、整词、权重迁移三个试打窗口，记录真实语境与个人词训练、跨项目混写、逐键回放和延迟。
- [v0.4.0-rc1 对照与取舍](results/round-0.5.md) 包含工程混写、同音词、成语、按键纠错和逐键延迟。
- [W2 在 Mac 上的三项实验](results/w2-mac.md) 包含两种语境微调、逐键缓存对照、英文组合词试打和跨机复现方法。
- [W2 CUDA 复训与 M1 Pro 回放](results/w2-cuda.md) 记录本次迁移、训练耗时和新旧模型对比。
- [版本简史](VERSIONS.md)：每个版本的关键改动、结论和对应提交。讨论时用版本名。
- [模型架构图](architecture.html)：一张图看懂现在的模型，含逐步示例、束搜索和规模。
- [本机复训和架构实验](results/mac-mlx.md)：0.3.0 MLX 的完整对照。

## 方向
- [W2 之后](W2-NEXT.md) 讨论同码不同前文、连打中途丢词和输入时机。
- [round-0.5 工单存档](NEXT.md) 保留原始验收目标。
- [接下来的方向](ROADMAP.md)：已确认的结论和分阶段计划（数据 → 模型 → 交互），含邻键纠错。**优先级以这里为准。**
- [训练语料现状与补充清单](DATA.md)：语料构成、微博偏差的证据、缺什么、怎么配比、Qwen 能做什么。
- [下一步架构方向](REDESIGN.md)：各架构设想的推理和细节。
- [架构评估](ARCHITECTURE.md)：乙算不算端到端、局限在哪。

## 当前工作
- [当前任务](TASKS.md)：近期任务、固定回归用例、复测命令
- [错例排查工具](BADCASE.md)
- [候选窗界面](UI.md)：设计取舍、液态玻璃的用法、踩过的坑和验证方法
- [待清理清单](CLEANUP.md)

## 乙方案（联合模型）
- [从按键到文字的端到端蓝图](END_TO_END.md)
- [乙方案如何读词表](LEXICON.md)
- [跨机复训与 INT4 试打](RETRAIN.md)

## 存档
- [训练与评测](TRAINING.md)：甲（编码器 + CRF）的训练，以及当时的本机输入回放、固定评测集和中英混打评测命令
- [改进方案](PLAN.md)：甲 0.2.12 时期的候选展示、长句、词库方案
- [甲 0.2.11～0.2.12 的验收记录](results/acceptance-0.2.md)

## 实验报告（`results/`）

**乙 · 联合模型**
- [round-0.5 整句准确率和输入延迟](results/round-0.5.md)
- [round-0.4 英文后接中文及分领域联合训练](results/round-0.4.md)
- [domains-v1 分领域续训与容量对照](results/domains-v1.md)
- [按键与文字历史联合生成](results/transduce.md)：0.3.0 的主报告，查重后 v1 测试
- [乙的下一轮实验](results/lccc-joint.md)：LCCC 预训练、束宽、局部交叉注意力、原生计时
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
