# 在另一台机器重训 `transduce-adapt`

从已训好的按键主干 `switch-large` 开始，依次训练文字因果模型、联合模型、扩大语料续训和英文提示。主干及更早的实验链不在这里重训。RTX 5070 12 GB 上四步训练合计约 7 分钟，另加评测时间。

## 需要什么

- NVIDIA GPU，支持 BF16 的 CUDA 版 PyTorch，以及 NumPy、safetensors。缺少的包按报错补装。
- 本仓库的代码。
- [`data/retrain.sha256`](../data/retrain.sha256) 列出的训练输入。它们不进 git，需要从现有训练机按相对路径拷贝。个人日志和词库不在其中。

在现有训练机的工作目录打包，拷到新机器的 `flytype/` 下解开：

```sh
cut -c67- /path/to/repo/flytype/data/retrain.sha256 | tar -czf ~/flytype-retrain.tar.gz -T -
# 新机器，flytype/ 下
tar -xzf ~/flytype-retrain.tar.gz
bash general/retrain.sh
```

## 怎样算「差不多」

原模型的开发集首选 / 前三：

| 评测 | 结果 |
|---|---:|
| 中文开发 880 | 587 / 723 |
| 综合开发 1,040 | 666 / 813 |

种子固定，但显卡和 BF16 计算会带来小幅波动。查重后的完整结果见[结果记录](../results/transduce.md)。

## 装回 Mac

把 `private/key-actions/` 下的 `table.json`、`hints.json` 和 `transduce-adapt/model.safetensors` 拷回 Mac 的相同路径，再运行 `bash build-cursor.sh --check`。
