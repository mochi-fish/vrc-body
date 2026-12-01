#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# 把预览脚本装进一个已经装好骨架的 Unity 项目，离线渲染一批录好的帧。项目不能开着。换 avatar 只改前三个参数。
# 用法：sh unity/render.sh <项目目录> <场景路径> <avatar 名> <帧目录> <输出目录> <平滑秒数> [出图 1/0]
. "$(dirname "$0")/../tools/win-common.sh"
P="$1"; SCENE="$2"; AV="$3"; FR="$4"; OUT="$5"; TAU="$6"; IMG="${7:-1}"
UNITY="$(unity_exe "$P")"
mkdir -p "$P/Assets/VrcMotionPreview" "$P/Assets/Editor/VrcMotion" "$OUT"
cp "$C/unity/Runtime/MotionPreview.cs" "$P/Assets/VrcMotionPreview/"
cp "$C/unity/Editor/VrcMotionPreviewBatch.cs" "$P/Assets/Editor/VrcMotion/"
export VRCMOTION_SCENE="$SCENE" VRCMOTION_AVATAR="$AV" VRCMOTION_FRAMES="$(cygpath -m "$FR")" VRCMOTION_OUT="$(cygpath -m "$OUT")" VRCMOTION_TAU="$TAU" VRCMOTION_IMAGES="$IMG"
LOG="$OUT/unity.log"
date +%H:%M:%S
timeout 900 "$UNITY" -batchmode -projectPath "$(cygpath -w "$P")" -executeMethod VrcMotionPreviewBatch.Render -logFile "$(cygpath -w "$LOG")"
echo "unity-exit=$?"
date +%H:%M:%S
grep -E '\[VRCMOTION\]|error CS' "$LOG" | sort -u -t'|' | cut -c1-240 | head -30
[ -f "$OUT/bone-error.txt" ] && cut -c1-300 "$OUT/bone-error.txt"
