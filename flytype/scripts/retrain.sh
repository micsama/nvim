#!/bin/bash
# 在 flytype/ 下、带 CUDA 版 PyTorch 的环境中运行。输入清单见 docs/RETRAIN.md。
set -euo pipefail
cd "$(dirname "$0")/.."
sha256sum --quiet -c data/retrain.sha256
python -c 'import torch; assert torch.cuda.is_available() and torch.cuda.is_bf16_supported()'
python -u -m training.model.causal
if [[ "${1:-}" == "--int4" ]]; then
    python -u -m training.model.key_matches
    bash scripts/run_lccc.sh
    python -u -m training.model.transduce --phrases --lccc
    python -u -m training.model.qat
    exit 0
fi
python -u -m training.model.transduce
python -u -m training.model.transduce --extend
python -u -m training.model.key_matches
python -u -m training.model.transduce --adapt
python -u -m training.eval.check_transduce transduce-adapt --device cuda
python -u -m training.eval.check_transduce transduce-adapt --device cuda --split joint-dev
