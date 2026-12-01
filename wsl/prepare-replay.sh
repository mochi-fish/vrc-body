#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 准备在 WSL 里离线重算（A/B 比重定向算法用）：装表求解代码、打补丁、换成这个 avatar 的肌肉范围，
# 再把录好的两组帧（<名字>-m1、<名字>-m2，tools/ws_record.py 或 tools/record-frames.mjs 录的）还原成动作。
# 用法（WSL 里）：bash wsl/prepare-replay.sh <帧目录前缀，如 /mnt/c/.../frames/base>
set -e
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
[ -n "$1" ] || { echo "usage: prepare-replay.sh <frames prefix>"; exit 2; }
bash "$W/wsl/install-server.sh"
stage_calib ardy >/dev/null
mkdir -p "$R/motion" "$RUN"
cd "$RUN"
for M in m1 m2; do
  "$R/.venv-ardy/bin/python" "$W/tools/frames_to_npz.py" "$1-$M" "$R/motion/$M" | tail -2
done
echo setup-done
