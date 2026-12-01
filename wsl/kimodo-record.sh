#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 用 Kimodo 录测试动作（和 ARDY 那套一样的 m1、m2，或站立 stand），存到 $R/motion/<名字>。
# 用法（WSL 里）：bash wsl/kimodo-record.sh <m1|m2|stand> <输出目录名>
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
cp "$W/server/kimodo_engine.py" "$MS/kimodo_engine.py"
mkdir -p "$RUN" "$R/motion" && cd "$RUN" || exit 1
export HF_HOME=${HF_HOME:-$R/hf}
export PYTHONPATH=$R/extra-py${PYTHONPATH:+:$PYTHONPATH}
"$R/.venv-kimodo/bin/python" -u "$W/tools/record_kimodo.py" "$R/motion/$2" "$1" 2>&1 | grep -v -E 'it/s\]|Loading weights|Fetching' | tail -30
