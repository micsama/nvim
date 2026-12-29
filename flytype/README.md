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
