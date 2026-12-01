#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# WSL 里跑 Kimodo 动作服务器（30 fps，带原始关节），只听 127.0.0.1。前台跑：wsl 进程活着服务器就活着。
# 用 calib/kimodo/ 下这个 avatar 的表（或 VRC_BODY_CALIB 指的那张）。先跑过 wsl/install-server.sh。
# 参数：大腿扭转 1/0（avatar 上传时带了 LLegTW、RLegTW 才给 1，缺省 1）。
# 用法（Windows 这边）：wsl -d <发行版> -- bash /mnt/c/<本仓路径>/wsl/server-kimodo.sh [1|0]
# 停：wsl/server-stop.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need "$R/.venv-kimodo/bin/python" "create .venv-kimodo first (README)"
grep -q KimodoEngine "$MS/server.py" || { echo "run wsl/install-server.sh first" >&2; exit 1; }
stage_calib kimodo
export HF_HOME=${HF_HOME:-$R/hf}
export PYTHONPATH=$R/extra-py${PYTHONPATH:+:$PYTHONPATH}
export RETARGET_LEG_TWIST=${1:-${RETARGET_LEG_TWIST:-1}}
export RAW_ROTS=${RAW_ROTS:-1}
echo "kimodo server on 127.0.0.1:$MOTION_PORT, leg twist $RETARGET_LEG_TWIST"
command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader
mkdir -p "$RUN" && cd "$RUN" || exit 1
exec "$R/.venv-kimodo/bin/python" -u "$MS/server.py" --model kimodo --raw --host 127.0.0.1 --port "$MOTION_PORT"
