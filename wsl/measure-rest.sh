#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 从一组站立动作量 rest_pose.json（胸口、胯部朝向，脚和小腿的夹角，最低点），写到 calib/<模型>/。
# 这是动作模型的性质，不随 avatar 变：本仓已经带了 ARDY 和 Kimodo 各一份，换动作模型或想重量时才跑。
# 站立动作：ARDY 用 tools/record_stand.py 录，Kimodo 用 wsl/kimodo-record.sh stand <名字>。
# 用法（WSL 里）：bash wsl/measure-rest.sh <ardy|kimodo> <站立动作目录名（$R/motion 下）>
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
case "$1" in ardy|kimodo) ;; *) echo "usage: measure-rest.sh <ardy|kimodo> <stand motion dir>"; exit 2 ;; esac
mkdir -p "$RUN" && cd "$RUN" || exit 1
"$R/.venv-ardy/bin/python" "$W/tools/measure_chest.py" "$R/motion/$2" "$W/calib/$1/rest_pose.json"
