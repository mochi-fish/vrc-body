#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 在 WSL 里用当前的求解代码把一组动作重算一遍，帧直接写到 Windows 那边。tools/iterate.sh 调它。
# 第四个参数是表（WSL 路径，旁边要有 rest_pose.json），缺省 calib/ardy/arm_calib.json（或 VRC_BODY_CALIB）。
# 用法（WSL 里）：bash wsl/replay.sh <m1|m2|动作目录名> <输出目录，/mnt/c/...> "<环境变量赋值>" [表]
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
cp "$W/server/arm_calib.py" "$MS/arm_calib.py"
mkdir -p "$RUN" && cd "$RUN" || exit 1
rm -rf "$2"
export RETARGET_ARM_CALIB=${4:-$(calib_for ardy)}
env $3 "$R/.venv-ardy/bin/python" "$W/tools/replay.py" "$R/motion/$1" "$2" 2>&1 | grep -E 'Traceback|Error|error|replay-done|hip model|arm_calib:' | cut -c1-200
