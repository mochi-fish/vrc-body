#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 在 WSL 里用最新的求解代码和这个 avatar 的表（ARDY 那份）跑一个 tools/ 下的 python 脚本。
# 用法（WSL 里）：bash wsl/run.sh <脚本名> [参数...]
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
stage_calib ardy >/dev/null
mkdir -p "$RUN" && cd "$RUN" || exit 1
script=$1; shift
"$R/.venv-ardy/bin/python" "$W/tools/$script" "$@" 2>&1 | grep -v -E '^(hip model|arm_calib:)'
