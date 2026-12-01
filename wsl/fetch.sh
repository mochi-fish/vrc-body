#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 在 WSL 里把三个上游仓库取到测过的提交：ProjectGabriel-Remastered（动作服务器，AGPL-3.0）、Kimodo、ARDY（都是 Apache-2.0）。
# 只取代码，不下权重。已经在的目录不动，只核对提交对不对。
# 用法（WSL 里）：bash wsl/fetch.sh
set -e
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
mkdir -p "$R"

get() {  # $1 = 目录名，$2 = 地址，$3 = 提交
  local dir=$R/$1
  if [ ! -d "$dir/.git" ]; then
    git init -q "$dir"
    git -C "$dir" remote add origin "$2"
    git -C "$dir" fetch -q --depth 1 origin "$3"
    git -C "$dir" checkout -q FETCH_HEAD
  fi
  local head; head=$(git -C "$dir" rev-parse HEAD)
  if [ "$head" = "$3" ]; then
    echo "$1: $3"
  else
    echo "$1: at $head, tested with $3. patches may not apply; check out $3 or update the patches." >&2
  fi
}

get gabriel "$GABRIEL_URL" "$GABRIEL_COMMIT"
get kimodo "$KIMODO_URL" "$KIMODO_COMMIT"
get ardy "$ARDY_URL" "$ARDY_COMMIT"
echo "next: create the venvs (README), then bash wsl/install-server.sh"
