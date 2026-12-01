#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# 量这个 avatar 的表（约 1 分钟），Unity 项目不能开着。之后跑 finish_calib.sh。
# 表是从这个 avatar 量出来的，归 avatar 的主人管：不要提交进公开仓库（.gitignore 已经挡了 calib/*/arm_calib*.json）。
# 用法：sh tools/calibrate.sh <项目目录> <场景路径> <avatar 名> <输出 json>
#   输出放 calib/ardy/arm_calib.json 或 calib/kimodo/arm_calib.json（两个动作模型各一份，finish_calib 时各算各的脚偏差）
. "$(dirname "$0")/win-common.sh"
P="$1"; SCENE="$2"; AV="$3"; OUT="$4"
[ -n "$OUT" ] || { echo "usage: calibrate.sh <project> <scene> <avatar> <out json>"; exit 2; }
UNITY="$(unity_exe "$P")"
mkdir -p "$P/Assets/VrcMotionPreview" "$P/Assets/Editor/VrcMotion" "$(dirname "$OUT")"
cp "$C/unity/Runtime/MotionPreview.cs" "$P/Assets/VrcMotionPreview/"
cp "$C/unity/Editor/VrcMotionPreviewBatch.cs" "$P/Assets/Editor/VrcMotion/"
LOG="$(dirname "$OUT")/unity.log"
rm -f "$OUT"
export VRCMOTION_SCENE="$SCENE" VRCMOTION_AVATAR="$AV" VRCMOTION_CALIBRATE="$(cygpath -m "$OUT")"
timeout 900 "$UNITY" -batchmode -projectPath "$(cygpath -w "$P")" -executeMethod VrcMotionPreviewBatch.Render -logFile "$(cygpath -w "$LOG")"
echo "unity-exit=$?"
grep -E '\[VRCMOTION\]|error CS' "$LOG" | cut -c1-200 | head -40
[ -f "$OUT" ] || { echo "FAILED: no table written"; exit 1; }
echo "table written: $OUT"
