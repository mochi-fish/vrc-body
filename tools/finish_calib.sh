#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# 换 avatar 的最后一步：表量好后在 WSL 里重算一轮、Unity 渲染，算站立时脚的偏差，写回表的 floorBias。
# 先要跑过 calibrate.sh 和 wsl/prepare-replay.sh（或录好对应动作模型的 m1/k1），肌肉范围也要换成这个 avatar 的
# （VrcMotionBatch 导出；脊柱、头、手臂、腿都已经不靠它，只剩手腕以外的回退路径用）。
# 动作集要和表的动作模型一致：calib/ardy/ 的表用 ARDY 录的（缺省 m1），calib/kimodo/ 的表用 Kimodo 录的。
# 写完重启动作服务器（wsl/server-*.sh 每次启动都把表重新装进去）。
# 用法：sh tools/finish_calib.sh <calib json> <项目目录> <场景路径> <avatar 名> [动作集]
. "$(dirname "$0")/win-common.sh"
CAL="$1"; PROJECT="$2"; SCENE="$3"; AVATAR="$4"; MOT="${5:-m1}"
[ -n "$AVATAR" ] || { echo "usage: finish_calib.sh <calib json> <project> <scene> <avatar> [motion set]"; exit 2; }
[ -f "$(dirname "$CAL")/rest_pose.json" ] || { echo "no rest_pose.json next to $CAL (put the table in calib/ardy/ or calib/kimodo/)"; exit 2; }
CALM="$(cygpath -m "$CAL")"
TABLE_AV="$(node -e "console.log(JSON.parse(require('fs').readFileSync(process.argv[1],'utf8')).avatar)" "$CALM")" || exit 1
[ "$TABLE_AV" = "$AVATAR" ] || { echo "table is for '$TABLE_AV', not '$AVATAR'. nothing written."; exit 1; }
node -e "const f=process.argv[1],d=JSON.parse(require('fs').readFileSync(f,'utf8'));d.floorBias=0;require('fs').writeFileSync(f,JSON.stringify(d))" "$CALM" || exit 1
export VRCMOTION_PROJECT="$PROJECT" VRCMOTION_SCENE_PATH="$SCENE" VRCMOTION_AVATAR_NAME="$AVATAR" VRC_BODY_CALIB_WSL="$(to_wsl "$CAL")"
sh "$C/tools/iterate.sh" calib-pass "X=1" 0 0 "$MOT" 2>&1 | grep -E 'rror|FAIL|xception' | cut -c1-200
OUT="$(node "$(cygpath -m "$C/tools/floor_bias.mjs")" "$(cygpath -m "$C/renders/calib-pass")" "$CALM")" || { echo "floor bias failed, floorBias left at 0"; exit 1; }
echo "floor bias: $OUT"
node -e "const f=process.argv[1],o=JSON.parse(process.argv[2]),d=JSON.parse(require('fs').readFileSync(f,'utf8'));d.floorBias=o.bias;require('fs').writeFileSync(f,JSON.stringify(d));console.log('floorBias',d.floorBias)" "$CALM" "$OUT" || exit 1
echo "done. restart the motion server (wsl/server-stop.sh, then wsl/server-kimodo.sh or wsl/server-ardy.sh)"
