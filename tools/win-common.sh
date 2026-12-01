# SPDX-License-Identifier: AGPL-3.0-only
# tools/ 和 unity/ 下 Windows 这边（Git Bash）的脚本 source 这一份，不单独跑。
#   C            本仓（从这个文件的位置推）
#   UNITY_EXE    Unity 编辑器；缺省按项目的 ProjectVersion.txt 找 Unity Hub 的标准安装位置
#   VRC_BODY_WSL_DISTRO  跑动作服务器、重算的 WSL 发行版；不设就用缺省发行版
C=$(cd "$(dirname "$0")/.." && pwd)

unity_exe() {  # $1 = 项目目录
  if [ -n "$UNITY_EXE" ]; then echo "$UNITY_EXE"; return; fi
  local ver; ver=$(sed -n 's/^m_EditorVersion: //p' "$1/ProjectSettings/ProjectVersion.txt" | tr -d '\r')
  echo "/c/Program Files/Unity/Hub/Editor/$ver/Editor/Unity.exe"
}

# Windows 路径 -> WSL 里看到的 /mnt/<盘>/... 路径（WSL 的自动挂载根是缺省的 /mnt 时）
to_wsl() {
  local p; p=$(cygpath -m "$1")
  local d; d=$(printf '%s' "${p:0:1}" | tr 'A-Z' 'a-z')
  printf '/mnt/%s%s\n' "$d" "${p:2}"
}

# 这几个变量在 Windows 这边设了的话原样带进 WSL（值要写 WSL 里的路径）
export WSLENV="VRC_BODY_WSL_HOME:MOTION_SERVER_DIR:VRC_BODY_CALIB:VRC_BODY_MUSCLE_RANGES:MOTION_PORT${WSLENV:+:$WSLENV}"

run_wsl() {  # 跑本仓 wsl/ 下的一个脚本：run_wsl <脚本名> [参数...]
  local s=$1; shift
  if [ -n "$VRC_BODY_WSL_DISTRO" ]; then
    MSYS_NO_PATHCONV=1 wsl -d "$VRC_BODY_WSL_DISTRO" -- bash "$(to_wsl "$C/wsl/$s")" "$@"
  else
    MSYS_NO_PATHCONV=1 wsl -- bash "$(to_wsl "$C/wsl/$s")" "$@"
  fi
}
