#!/bin/bash
# 在 flytype/ 下、带 CUDA 版 PyTorch 的环境中运行。输入清单见 RETRAIN.md。
set -euo pipefail
cd "$(dirname "$0")/.."
sha256sum --quiet -c data/retrain.sha256
python -c 'import torch; assert torch.cuda.is_available() and torch.cuda.is_bf16_supported()'
python -u -m general.causal
python -u -m general.transduce
python -u -m general.transduce --extend
python -u -m general.key_matches
python -u -m general.transduce --adapt
python -u -m general.check_transduce transduce-adapt --device cuda
python -u -m general.check_transduce transduce-adapt --device cuda --split joint-dev
