#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# 一轮 A/B：在 WSL 里用环境变量选的算法重算一组动作，Unity 无窗口渲染并算角度差。先跑一次 wsl/prepare-replay.sh。
# 用法：sh tools/iterate.sh <变体名> "<环境变量，如 RETARGET_ARM_FRAME=chest>" [出图 1/0] [平滑秒数] [动作集，缺省 m1]
# 必须设：VRCMOTION_PROJECT（Unity 项目目录）、VRCMOTION_SCENE_PATH（场景路径）、VRCMOTION_AVATAR_NAME（场景里的 avatar 名）。
# 可选：VRC_BODY_CALIB_WSL（表的 WSL 路径，旁边要有 rest_pose.json；缺省 calib/ardy/arm_calib.json）。
# 帧写到 frames/<变体名>，渲染结果写到 renders/<变体名>（都不进仓库）。
. "$(dirname "$0")/win-common.sh"
NAME="$1"; ENVS="$2"; IMG="${3:-0}"; TAU="${4:-0}"; MOT="${5:-m1}"
case "$NAME" in ''|*/*|.*) echo "bad name: $NAME"; exit 2 ;; esac
: "${VRCMOTION_PROJECT:?set VRCMOTION_PROJECT}" "${VRCMOTION_SCENE_PATH:?set VRCMOTION_SCENE_PATH}" "${VRCMOTION_AVATAR_NAME:?set VRCMOTION_AVATAR_NAME}"
mkdir -p "$C/frames"
run_wsl replay.sh "$MOT" "$(to_wsl "$C/frames")/$NAME" "$ENVS" ${VRC_BODY_CALIB_WSL:+"$VRC_BODY_CALIB_WSL"}
ls "$C/frames/$NAME" | wc -l
OUT="$C/renders/$NAME"
rm -rf "$OUT"
sh "$C/unity/render.sh" "$VRCMOTION_PROJECT" "$VRCMOTION_SCENE_PATH" "$VRCMOTION_AVATAR_NAME" "$C/frames/$NAME" "$OUT" "$TAU" "$IMG" 2>&1 | grep -E 'mean=.*\||error CS|FAIL' | cut -c1-300
node "$(cygpath -m "$C/unity/saturation.mjs")" "$(cygpath -m "$C/frames/$NAME")" 2>&1 | tail -1 | cut -c1-200
