#!/bin/bash
# Run from flytype/ in the existing CUDA environment. Each stage has separate weights.
set -euo pipefail
base=private/key-actions
if [[ "${1:-}" != "--after-lm" ]]; then
    mkdir -p "$base/causal-lccc"
    python -u -m training.model.causal --lccc > "$base/causal-lccc/run.log" 2>&1
fi
python -c 'import json; assert json.load(open("private/key-actions/causal-lccc/training.json"))["epoch"] == 2'
for stage in transduce transduce-more transduce-adapt; do
    dest="$base/$stage-lccc"
    mkdir -p "$dest"
    flags=()
    case "$stage" in
        transduce-more) flags+=(--extend) ;;
        transduce-adapt) flags+=(--adapt) ;;
    esac
    echo "training $stage"
    python -u -m training.model.transduce --lccc "${flags[@]}" > "$dest/run.log" 2>&1
    echo "evaluating $stage"
    python -u -m training.eval.check_transduce "$stage" --lccc --device cuda > "$dest/dev.log" 2>&1
done
python -u -m training.eval.check_transduce transduce-adapt --lccc --device cuda --split joint-dev > "$dest/dev-clean.log" 2>&1
echo "done"
