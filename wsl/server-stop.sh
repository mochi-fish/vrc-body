#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# 停掉 WSL 里这份 motion_server 起的动作服务器（Windows 那边结束 wsl 进程不一定带走 Linux 里的 python）。
# 只认命令行里带 $MS/server.py 的进程。
# 用法（Windows 这边）：wsl -d <发行版> -- bash /mnt/c/<本仓路径>/wsl/server-stop.sh
. "$(dirname "${BASH_SOURCE[0]}")/common.sh"
pids=$(pgrep -f -- "$MS/server.py")
if [ -n "$pids" ]; then
  kill $pids && echo "stopped $pids"
else
  echo "not running"
fi
sleep 2
pgrep -f -- "$MS/server.py" >/dev/null && echo "still running" || true
