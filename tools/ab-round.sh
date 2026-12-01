#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# 一轮对比：同样的动作算两遍（缺省 m1、m2），只比数。用法：sh tools/ab-round.sh <名字> "<环境变量>" [出图 1/0]
# 环境变量至少给一个赋值，比如 X=1。AB_MOTIONS 换动作集（如 "k1 k2"），AB_TAU 换平滑。iterate.sh 要的变量照样要设。
. "$(dirname "$0")/win-common.sh"
NAME="$1"; ENVS="$2"; IMG="${3:-0}"
FILES=""
for M in ${AB_MOTIONS:-m1 m2}; do
  sh "$C/tools/iterate.sh" "$NAME-$M" "$ENVS" "$IMG" "${AB_TAU:-0.07}" "$M" 2>&1 | grep -E 'FAIL|xception|error CS|Traceback' | cut -c1-240
  FILES="$FILES $(cygpath -m "$C/renders/$NAME-$M/bone-error.txt")"
done
node "$(cygpath -m "$C/tools/summary.mjs")" $FILES
