# SPDX-License-Identifier: AGPL-3.0-only
# wsl/ 下各脚本开头 source 这一份，不单独跑。
#   W   本仓（从这个文件的位置推出来，通常是 /mnt/c/... 下的 Windows 目录）
#   R   WSL 里放上游代码、venv、权重缓存的目录：环境变量 VRC_BODY_WSL_HOME，缺省 ~/vrc-body
#   MS  Gabriel 的 motion_server 目录：环境变量 MOTION_SERVER_DIR，缺省 $R/gabriel/motion_server
#   RUN 服务器和工具的工作目录（$R/run）
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
R=${VRC_BODY_WSL_HOME:-$HOME/vrc-body}
MS=${MOTION_SERVER_DIR:-$R/gabriel/motion_server}
RUN=$R/run
export VRC_BODY_WSL_HOME=$R MOTION_SERVER_DIR=$MS

# 测过的上游提交。换提交以后补丁脚本的锚点可能对不上，补丁会报错退出、不改文件。
GABRIEL_URL=https://github.com/HoppouAI/ProjectGabriel-Remastered.git
GABRIEL_COMMIT=ab5883be0cb12c3e75ff803609d6daec211cac4a
KIMODO_URL=https://github.com/nv-tlabs/kimodo.git
KIMODO_COMMIT=e1c219c99b4b94ba48be1fb6a1cbc64ecee4c954
ARDY_URL=https://github.com/nv-tlabs/ardy.git
ARDY_COMMIT=e706e27acc88070918308a10922b8f7174d0825e

# 动作服务器只听本机。WSL 缺省把 127.0.0.1 转给 Windows，Windows 那边的身体连 ws://127.0.0.1:8765。
MOTION_PORT=${MOTION_PORT:-8765}

# 这个 avatar 的表和肌肉范围（tools/calibrate.sh、unity/Editor/VrcMotionBatch.cs 产出，不进仓库）。
# 表旁边必须有同一个动作模型的 rest_pose.json：calib/ardy/、calib/kimodo/ 里各有一份。
calib_for() {  # $1 = ardy | kimodo
  echo "${VRC_BODY_CALIB:-$W/calib/$1/arm_calib.json}"
}
MUSCLE_RANGES=${VRC_BODY_MUSCLE_RANGES:-$W/calib/muscle_ranges.json}

need() {  # $1 = 路径，$2 = 缺了怎么办
  [ -e "$1" ] || { echo "missing: $1" >&2; echo "$2" >&2; exit 1; }
}

# 把这个 avatar 的表、站姿数据、肌肉范围装进 motion_server。没有表时 RETARGET_ARM_CALIB=0，用上游的重定向。
stage_calib() {  # $1 = ardy | kimodo
  local cal; cal=$(calib_for "$1")
  cp "$W/server/arm_calib.py" "$MS/arm_calib.py"
  if [ -f "$cal" ]; then
    cp "$cal" "$MS/arm_calib.json"
    cp "$(dirname "$cal")/rest_pose.json" "$MS/rest_pose.json"
    export RETARGET_ARM_CALIB=$MS/arm_calib.json
    echo "calib table: $cal"
  else
    export RETARGET_ARM_CALIB=0
    echo "no calib table at $cal: using upstream retargeting (see docs/new-avatar.md)"
  fi
  if [ -f "$MUSCLE_RANGES" ]; then
    [ -f "$MS/muscle_ranges.gabriel.json" ] || cp "$MS/muscle_ranges.json" "$MS/muscle_ranges.gabriel.json"
    cmp -s "$MUSCLE_RANGES" "$MS/muscle_ranges.json" || cp "$MUSCLE_RANGES" "$MS/muscle_ranges.json"
  fi
}
