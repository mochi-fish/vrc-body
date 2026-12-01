# vrc-body

中文 | [English](README_en.md)

让一个 AI 角色借用户自己开着的**桌面模式 VRChat**，用 OSC 动 avatar 的身体、在头顶聊天框说话。我们写它是给 DSH 里的「大肥鱼」用的，但这里没有她专属的东西：任何能按下面的协议说话的程序都能驱动它。

它分三块：

- **身体**（`vrc_body.py`，Windows）：桥的子进程。从动作服务器收一帧帧 FBT 参数，平滑以后按 60 Hz 用 OSC 发给 VRChat；排队发聊天框；有看门狗，出事就把身体交还给游戏。
- **动作服务器**（WSL，GPU）：[ProjectGabriel-Remastered](https://github.com/HoppouAI/ProjectGabriel-Remastered) 的 motion server，加本仓的补丁：Kimodo 引擎（`server/kimodo_engine.py`）、按 avatar 标定的重定向（`server/arm_calib.py`）、原始数据带旋转。本仓不带它的代码，按钉住的提交现取、再打补丁。
- **标定和比对工具**（`tools/`、`unity/`）：在 Unity 里给一个 avatar 量一张表，离线重算、渲染、比角度差。

许可：AGPL-3.0-only，是 ProjectGabriel-Remastered 的衍生作品，带上游 NOTICE 的第 7 条附加条款（见 `NOTICE`）。Kimodo、ARDY、模型权重、文本编码器本仓都不带，见 `THIRD-PARTY-NOTICES`。

## 先读：风险

**它用的是你自己的 VRChat 账号。**

- VRChat 的服务条款（2026-10-23 生效的版本）§13.2(i) 不许以「与个人人类使用不一致」的方式使用，§13.2(j) 不许用自动化手段访问平台。让程序驱动你的 avatar、替你在聊天框说话，很可能落在这两条里。后果可能是账号被停或被终止，由你自己承担。
- OSC 是 VRChat 官方提供的接口，本仓不修改客户端（§12、§13.2(k) 也不许改）。这只说明它不碰客户端，不说明这样用就合规。
- 本仓不提供、也不会接受任何躲避检测或绕过限制的办法。

**OSC 真的会动你的 avatar。** 身体发到 VRChat 默认的 9000 端口时，正开着的那台 VRChat 里的 avatar 就会动、会走（`--loco 1`）、会在头顶说话。所以：

- `--osc-port 9000` 必须同时给 `--allow-9000`，否则身体报错退出、什么都不发。测试一律用别的端口（本仓的测试用 18765、19010、19020）。
- 身体自己守：0.5 秒没新帧，移动输入归零；3 秒没新帧，身体交还给游戏；动作服务器断开、桥没了（stdin 断开），都先交还身体再说。交还就是 `FBT/Enable=false`、移动输入归零。
- 别的进程也在往 9000 发 OSC 时会互相打架；`--listen-port 0` 不听 9001，不抢用户别的 OSC 工具的包。

**只支持桌面模式。** 动作是按桌面模式下 Gabriel 的 FBT 骨架参数推的，VR 模式下头和手归头显、手柄管，不适用。桥只在 VRChat 的命令行和日志开头都有 `--no-vr` 时才接，VR 模式不接；它也不开、不关游戏进程。

**VRChat 的日志可以被世界里的 Udon 脚本伪造。** 桥（不在本仓）靠读 `output_log_*.txt` 知道进了哪个房间、谁来了、自己是谁。世界脚本能往同一个日志里写一模一样的行，所以要把日志里的字都当成别人写的。我们查到过的症状和桥那边的对策：

| 症状 | 对策 |
|---|---|
| 伪造的 `Finished entering world.` 一遍遍触发「进门了」 | 每次进门只认一次；所有从日志来的消息共用一个间隔（60 秒），压下来的到点再说 |
| 伪造的玩家进出、「自己是谁」、房间、退出行；名单无限长 | 自己是谁只认进第一个房间前那一行；名字必须带 `usr_` id，清洗、限长、加引号；名单最多记 80 人、列 12 个 |
| 玩家名、世界名原样进了角色的会话，能冒充别人说话 | 名字去掉隐藏字符、归一化、限长、加「」再送 |
| 超长的伪造行让桥以为不在房间里、自己离开 | 超过 600 字的行整行不认，实时读和接上时回放用同一个过滤 |
| 房间里任何一次投票踢人都被当成「自己被踢」 | 出事只认说自己的那几行，只送一句固定的话，原话不转 |

这些对策只能挡住「照着日志格式写」的伪造，挡不住所有花样：日志里来的消息一律当成别人说的话对待。

另外几件和身体有关的：

- 别人的话（群友、网页、别的 AI）引起的那一轮，桥不替角色说话、不动身体（`free`、`stop` 交还身体照样可以）。聊天框发出前桥会查隐私（QQ 号、本机路径这类），先去掉隐藏字符再查。
- 「正在输入」可能在后面来了别人的话以后还亮着：桥在那种轮次里会关掉它。
- 桥起的动作服务器，桥没了（崩溃）时可能留下来：桥只关自己起的那一个（`motionServer.stop`），留下的用 `wsl/server-stop.sh` 停。
- 动作服务器卡住时，身体靠看门狗交还，不会一直冻着或一直走。

## 怎么和桥连

桥是 [mochi-fish/fish-sessionless](https://github.com/mochi-fish/fish-sessionless) 里的 `packages/fish-bridge`（npm 包 `@mochi-fish/fish-bridge`）的 VRChat 一条（第 33 条，MIT，和本仓分开发布；缺省关，身份配置里 `bridge.features.vrc` 写 `true`、再放好 `<DSH_HOME>/vrchat/config.json` 才接）。连起来是这样：

```
DSH ── local-bridge（vrc 工具；说话走 im_send vrc:chatbox）
          │ stdin/stdout 的 JSON 行（桥发 op，身体回 ev）
          ▼
   vrc_body.py（身体，动作服务器唯一的客户端）
          │ ws://127.0.0.1:8765               │ OSC → 127.0.0.1:9000
          ▼                                    ▼
   WSL 里的动作服务器                     用户开着的 VRChat（桌面模式）
```

桥这样起身体：

```
<body...> --server <motionServer.url> --osc-port <oscIn> --listen-port 0 --loco 0|1 [--allow-9000]
```

`oscIn` 是 9000 时桥自己加 `--allow-9000`。协议（op、ev、看门狗）见 `docs/protocol.md`。

桥的配置（`~/.dsh/vrchat/config.json`）里和本仓有关的几项，路径换成你自己的：

```json
{
  "mode": "attach",
  "oscIn": 9000,
  "body": ["C:/path/to/vrc-body/.venv/Scripts/python.exe", "C:/path/to/vrc-body/vrc_body.py"],
  "motionServer": {
    "url": "ws://127.0.0.1:8765",
    "port": 8765,
    "start": ["wsl", "-d", "Ubuntu-24.04", "--", "bash", "/mnt/c/path/to/vrc-body/wsl/server-kimodo.sh", "1"],
    "stop": ["wsl", "-d", "Ubuntu-24.04", "--", "bash", "/mnt/c/path/to/vrc-body/wsl/server-stop.sh"]
  }
}
```

其余项（`riggedAvatars`、`maxMinutes`、`leftRoomMinutes`、`loco` 等）见桥那边的说明。`body` 不写时桥会找一个缺省位置，最好明写。

## 安装

### Windows（身体）

1. Python 3.13（3.11 以上应该都行），在本仓根目录：
   ```
   py -3.13 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. VRChat 用桌面模式起（启动参数带 `--no-vr`），在 Action Menu 里打开 OSC。要换端口就加 `--osc=<收>:127.0.0.1:<发>`，桥的 `oscIn` 跟着改。
3. avatar 要装过 Gabriel 的 FBT 骨架（`docs/new-avatar.md`），上传过。没有骨架的 avatar 身体动不了。
4. 标定、比对还要 Node.js（`tools/*.mjs`）、Unity（和 avatar 项目同一版）、Git Bash。

### WSL（动作服务器）

要一块 NVIDIA 显卡、WSL 里能用 CUDA，装好 `git` 和 [uv](https://docs.astral.sh/uv/)。下面在 WSL 里跑，`<本仓>` 是本仓在 WSL 里看到的路径（如 `/mnt/c/path/to/vrc-body`）。工作目录缺省是 `~/vrc-body`，用环境变量 `VRC_BODY_WSL_HOME` 换。

1. 取上游代码（ProjectGabriel-Remastered、Kimodo、ARDY，都钉在测过的提交）：
   ```
   bash <本仓>/wsl/fetch.sh
   ```
2. 建两个 venv（Python 3.11，torch 用 CUDA 12.6 的轮子）：
   ```
   cd ~/vrc-body
   uv venv .venv-ardy --python 3.11
   uv pip install --python .venv-ardy/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-ardy/bin/python -e ./ardy bitsandbytes websockets
   uv venv .venv-kimodo --python 3.11
   uv pip install --python .venv-kimodo/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-kimodo/bin/python -e ./kimodo bitsandbytes websockets
   ```
   我们测过的组合：Python 3.11.16，torch 2.14.1+cu126，bitsandbytes 0.50.2，websockets 17.4，transformers 5.8.1（ARDY）/ 5.1.0（Kimodo）。
3. 下文本编码器（约 5.5 GB；先读 `THIRD-PARTY-NOTICES` 里它的许可）：
   ```
   .venv-ardy/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Aero-Ex/KIMODO-Meta3_llm2vec_NF4', local_dir='gabriel/motion_server/text_encoders/llm2vec_nf4')"
   ```
   动作模型的权重第一次启动时自动下到 `~/vrc-body/hf`（`HF_HOME`）。
4. 把本仓的服务端装进 motion_server、打补丁（可重复运行）：
   ```
   bash <本仓>/wsl/install-server.sh
   ```
5. 起服务器（前台跑；从 Windows 起时 wsl 进程活着服务器就活着）：
   ```
   bash <本仓>/wsl/server-kimodo.sh 1     # Kimodo，30 fps；参数是大腿扭转，avatar 有 LLegTW/RLegTW 才给 1
   bash <本仓>/wsl/server-ardy.sh 0       # 或者 ARDY core8，20 fps
   bash <本仓>/wsl/server-stop.sh         # 停
   ```
   服务器只听 WSL 里的 127.0.0.1:8765（`MOTION_PORT` 可改）。WSL 缺省把 localhost 转给 Windows，所以 Windows 那边连 `ws://127.0.0.1:8765`；你改过 WSL 的网络模式的话自己确认这一点。
6. 不进 VRChat 先自测：在 Windows 那边 `.venv\Scripts\python tools\ws_check.py`（连上、发一个提示、收 12 秒帧、报帧率，不发 OSC）。

没有给 avatar 量表时，服务器用上游的重定向（`RETARGET_ARM_CALIB=0`），能动但手臂、脚的位置不准。量表见 `docs/new-avatar.md`，表的格式见 `docs/calib-format.md`。

## 目录

| 路径 | 是什么 |
|---|---|
| `vrc_body.py` | 身体进程（桥的子进程） |
| `motion_cli.py` | 手动驱动用的交互控制台（直接发 OSC 到 `--osc-port`，缺省 9000：会动正开着的 VRChat） |
| `server/` | 装进 Gabriel motion_server 的代码和三个补丁 |
| `wsl/` | WSL 里取上游、装服务端、起停服务器、离线重算的脚本 |
| `tools/` | 标定、录动作、离线比对、看 OSC 的脚本，和测试 |
| `unity/` | Unity 编辑器脚本：建骨架、量表、离线渲染、实时预览 |
| `calib/` | 两个动作模型的站姿数据、合成的示例表；你自己的表放这里，不进仓库 |
| `docs/` | 协议、表的格式、换 avatar |

常用环境变量：`VRC_BODY_WSL_HOME`（WSL 工作目录）、`MOTION_SERVER_DIR`（motion_server 目录）、`VRC_BODY_CALIB`（表）、`VRC_BODY_MUSCLE_RANGES`（肌肉范围）、`MOTION_PORT`（服务器端口）、`KIMODO_TEXT_ENCODER`（文本编码器目录）、`VRC_BODY_WSL_DISTRO`（Windows 这边的脚本用哪个 WSL 发行版）、`UNITY_EXE`（Unity 编辑器）。重定向的开关是 `RETARGET_*`（`server/arm_calib.py` 开头），Kimodo 的节奏是 `KIMODO_*`（`server/kimodo_engine.py`），Unity 那边是 `VRCMOTION_*`（`unity/Runtime/MotionPreview.cs`）。

## 离线比对

改重定向算法时，同一段动作算两遍比角度差，不进 VRChat：

1. 录测试动作：ARDY 用 `tools/record_motion.py`（`wsl/run.sh record_motion.py <输出> 10 m1`），Kimodo 用 `wsl/kimodo-record.sh m1 k1`；或者从运行中的服务器录（`tools/ws_record.py`、`tools/record-frames.mjs`，服务器要 `RAW_ROTS=1`，起服务器的脚本缺省开着）。
2. `bash wsl/prepare-replay.sh <帧目录前缀>`
3. Windows 这边：`sh tools/ab-round.sh <名字> "RETARGET_XXX=1"`，要设 `VRCMOTION_PROJECT`、`VRCMOTION_SCENE_PATH`、`VRCMOTION_AVATAR_NAME`。结果在 `renders/`，`tools/summary.mjs` 收成短表。

## 测试

只用假的或本机的东西，不碰真的 VRChat，也不发到 9000、9001。

```
# 身体出毛病时的行为：自己起假的动作服务器（18765），OSC 发到 19020
.venv\Scripts\python -B tools\test_vrc_body_faults.py

# 合成表能不能加载、解得回去（只要 numpy）
python -B tools/test_calib_example.py

# 身体 + 真的本机动作服务器（要先起服务器；OSC 发到 19010）
.venv\Scripts\python -B tools\test_vrc_body.py
```

测试的 OSC 接收端是一个包一个线程，机器忙的时候偶尔漏掉一条 OSC 断言；先单独重跑，还失败再看代码。
