#!/bin/bash
# 在 flytype/ 下、带 CUDA 版 PyTorch 的环境中运行。输入清单见 docs/RETRAIN.md。
set -euo pipefail
cd "$(dirname "$0")/.."
sha256sum --quiet -c data/retrain.sha256
python -c 'import torch; assert torch.cuda.is_available() and torch.cuda.is_bf16_supported()'
python -u -m general.causal
if [[ "${1:-}" == "--int4" ]]; then
    python -u -m general.key_matches
    bash general/run_lccc.sh
    python -u -m general.transduce --phrases --lccc
    python -u -m general.qat
    exit 0
fi
python -u -m general.transduce
python -u -m general.transduce --extend
python -u -m general.key_matches
python -u -m general.transduce --adapt
python -u -m general.check_transduce transduce-adapt --device cuda
python -u -m general.check_transduce transduce-adapt --device cuda --split joint-dev
