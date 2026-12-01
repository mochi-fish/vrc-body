#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 把本仓的服务端代码装进 Gabriel 的 motion_server，打三个补丁。可重复运行（补丁自己认得打过没有）。
#   server/kimodo_engine.py, server/arm_calib.py  拷进 motion_server
#   server/patch_server_raw.py     原始数据带骨头旋转（RAW_ROTS=1）
#   server/patch_server_kimodo.py  server.py 加 --model kimodo
#   server/patch_arm_frame.py      retarget_core.py：手臂相对胸口、用 arm_calib 的表（原文件留成 .orig）
# .venv-kimodo 里没有 websockets 时，从 .venv-ardy 拷一份到 $R/extra-py（服务器用 PYTHONPATH 带上），不联网。
# 用法（WSL 里）：bash wsl/install-server.sh
set -e
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
need "$MS/server.py" "run wsl/fetch.sh first"
mkdir -p "$RUN"
cp "$W/server/kimodo_engine.py" "$W/server/arm_calib.py" "$MS/"
for p in patch_server_raw.py patch_server_kimodo.py patch_arm_frame.py; do
  python3 "$W/server/$p" "$MS"
done
if [ -x "$R/.venv-kimodo/bin/python" ] && ! "$R/.venv-kimodo/bin/python" -c 'import websockets' 2>/dev/null; then
  if [ ! -d "$R/extra-py/websockets" ]; then
    src=$(ls -d "$R"/.venv-ardy/lib/python3.*/site-packages/websockets 2>/dev/null | head -1)
    if [ -n "$src" ]; then
      mkdir -p "$R/extra-py"
      cp -r "$src" "$R/extra-py/websockets"
    else
      echo "websockets missing in .venv-kimodo: install it there (see README)" >&2
    fi
  fi
  PYTHONPATH=$R/extra-py "$R/.venv-kimodo/bin/python" -c "import websockets; print('websockets', websockets.__version__)"
fi
echo install-done
