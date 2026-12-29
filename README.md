![vrc-body](docs/assets/banner.jpg)

<div align="center">

<sub>横幅立绘基于「大肥鱼」原始人设生成，随仓库以 AGPL-3.0-only 授权。</sub>

<br>

**简体中文** ｜ <a href="./README_en.md">English</a>

<br>

<div>
<a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--only-2A78D6?style=flat-square" alt="License: AGPL-3.0-only"></a>
<a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-1BAF7A?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+"></a>
<a href="https://docs.vrchat.com/docs/osc-overview"><img src="https://img.shields.io/badge/VRChat-OSC_%C2%B7_Desktop_Only-3F4F59?style=flat-square" alt="VRChat OSC Desktop Only"></a>
<a href="https://baka.studio/p/sessionless-architecture/"><img src="https://img.shields.io/badge/Design_Spec-sessionless--architecture-EB6834?style=flat-square" alt="Design Spec"></a>
</div>

<br>

<a href="#-先读风险与使用边界">先读：风险与边界</a> ｜
<a href="#-架构与桥接方式">架构与桥接</a> ｜
<a href="#-快速安装与启动">安装与启动</a> ｜
<a href="docs/protocol.md">进程协议</a> ｜
<a href="docs/new-avatar.md">换 Avatar 量表</a> ｜
<a href="#-离线比对与测试">离线比对与测试</a> ｜
<a href="#-许可与第三方说明">许可声明</a>

</div>

---

**`vrc-body`** 让一个 AI 角色借用用户自己开着的**桌面模式 VRChat（`--no-vr`）**，通过官方 OSC 接口动 Avatar 的身体、在头顶聊天框说话。我们写它是给 DSH（基于 DeepSeek Harness）里的陪伴体「大肥鱼」（**[`mochi-fish/dsh-fish`](https://github.com/mochi-fish/dsh-fish)**）用的，但**本仓没有任何她专属的绑定**：任何能按 `stdin/stdout` JSON 行协议（见 [`docs/protocol.md`](docs/protocol.md)）说话的程序都能直接驱动它。

🌊 **[配套单会话长期陪伴架构 `mochi-fish/fish-sessionless`](https://github.com/mochi-fish/fish-sessionless)** 与 **[最初交互式架构设计稿（baka.studio）](https://baka.studio/p/sessionless-architecture/)** —— 桥接侧的 VRChat 通道（`@mochi-fish/fish-bridge` 第 33 节，MIT，与本仓分开发布）即运行在该体系下，负责受众隔离、日志防伪清洗与聊天框出站隐私拦截。

整套管线由正交的三块组成：

- **身体进程（[`vrc_body.py`](vrc_body.py)，Windows）**：桥的子进程，也是动作服务器唯一的客户端。按帧接收 FBT 参数并插值平滑，按 **60 Hz** 用 OSC 发给 VRChat；排队发送头顶聊天框消息；内置看门狗，出事就把身体交还给游戏。
- **动作服务器补丁（[`server/`](server/)、[`wsl/`](wsl/)，WSL + GPU）**：基于 [ProjectGabriel-Remastered](https://github.com/HoppouAI/ProjectGabriel-Remastered) 的 `motion_server`，叠加本仓补丁——Kimodo 引擎（`server/kimodo_engine.py`）、逐 Avatar 标定重定向（`server/arm_calib.py`）与原始关节旋转输出。本仓不携带上游代码树，按钉死的提交现取后再打补丁。
- **标定与离线比对工具（[`tools/`](tools/)、[`unity/`](unity/)）**：在 Unity 里走真实的 FBT 控制器和约束给指定 Avatar 量一张标定表，支持离线重算、无窗口渲染与关节角度差对比。

<p align="center">
  <img src="docs/assets/architecture.svg" alt="vrc-body 桌面模式 VRChat 身体管线、看门狗与逐 Avatar 标定架构图" width="100%">
</p>

## ⚠️ 先读：风险与使用边界

> [!CAUTION]
> **它使用的是你自己的 VRChat 账号，账号风险由你自己承担。**
> - VRChat 服务条款（2026-10-23 生效版）**§13.2(i)** 禁止以「与个人人类使用不一致」的方式使用，**§13.2(j)** 禁止用自动化手段访问平台。让程序驱动你的 Avatar、替你在头顶聊天框说话，很可能落在这两条里，后果可能是账号被暂停或终止。
> - OSC 是 VRChat 官方提供的接口，本仓不修改客户端（§12、§13.2(k) 也不许改）。这只说明它不碰客户端，**不说明这样用就合规**。
> - 本仓**不提供、也不会接受**任何躲避检测或绕过限制的办法。

### 1. OSC 真的会动你正开着的 Avatar

身体发往 VRChat 默认端口 `9000` 时，正开着的那台 VRChat 里的 Avatar 就会动、会走（`--loco 1`）、会在头顶说话。因此设下硬性护栏：

- **`9000` 端口显式门禁**：`--osc-port 9000` 必须同时显式传入 `--allow-9000`，否则身体直接报错退出、什么都不发。测试一律走非默认端口（本仓测试固定使用 `18765`、`19010`、`19020`）。
- **看门狗自动交还身体**：`0.5 秒`没收到新帧，移动输入立即归零；`3 秒`没新帧，身体交还给游戏；动作服务器断开或桥进程退出（`stdin` 断开），都先交还身体再退出。交还即发送 `FBT/Enable=false` 并将移动输入归零。
- **不抢本地其他 OSC 工具的包**：若别的进程也在往 `9000` 发 OSC 会互相打架；传入 `--listen-port 0` 时不监听 `9001`，不抢用户其他 OSC 工具的回包。

### 2. 只支持桌面模式（`--no-vr`）

动作是按桌面模式下 Gabriel 的 FBT 骨架参数推算的；VR 模式下头和手归头显与手柄接管，不适用。桥只在 VRChat 命令行与日志开头同时带有 `--no-vr` 时才附着，VR 模式绝不附着；桥也**绝不启动或关闭游戏进程**。

### 3. VRChat 日志可被世界内的 Udon 脚本伪造

桥（不在本仓）靠读取 `output_log_*.txt` 获知进了哪个房间、谁进出了、自己是谁。世界内的 Udon 脚本能往同一份日志里写入一模一样的行，因此**必须把日志里的字全部当成别人说的话对待**。已查明的症状与桥侧对策：

| 症状 | 桥侧对策 |
|---|---|
| 伪造的 `Finished entering world.` 一遍遍触发「进门了」 | 每次进门只认一次；所有从日志来的消息共用一个 60 秒间隔，压下来的到点再说 |
| 伪造的玩家进出、「自己是谁」、房间与退出行；名单无限膨胀 | 「自己是谁」只认进第一个房间前那一行；名字必须带 `usr_` ID，清洗、限长、加引号；名单最多记 80 人、列 12 个 |
| 玩家名、世界名原样进入角色会话，能冒充别人说话 | 名字剥离隐藏字符、归一化、限长并加「」后再送入 |
| 超长伪造行让桥误判已不在房间里而自行离开 | 超过 600 字的行整行丢弃，实时读取与附着回放共用同一套过滤 |
| 房间里任何一次投票踢人都被当成「自己被踢」 | 出事只认说自己的那几行，只送一句固定提示，绝不转发日志原话 |

这些对策只能挡住「照着日志格式写」的伪造，挡不住所有花样：日志来源的消息始终按外人发言严格隔离。

### 4. 受众门、隐私拦截与残留进程兜底

- **外人触发轮不动、不代说**：别人的话（群友、网页、别的 AI）引起的那一轮，桥不替角色发聊天框、不动身体（`free`、`stop` 交还身体照常可用）。聊天框发出前桥会先剥离隐藏字符，再拦截隐私内容（QQ 号、本机路径等）。
- **「正在输入」防常亮**：若在准备回复途中插进来了外人的话，桥会在该轮次主动关掉聊天框的「正在输入」状态。
- **动作服务器启停边界**：桥崩溃退出时可能留下它拉起的动作服务器——桥只关自己启动的那一个（`motionServer.stop`），残留进程可用 `wsl/server-stop.sh` 手动停止。动作服务器卡住时，身体由看门狗兜底交还，不会一直冻住或一直往前走。

## 🔌 架构与桥接方式

桥是 **[`mochi-fish/fish-sessionless`](https://github.com/mochi-fish/fish-sessionless)** 中 `packages/fish-bridge`（npm 包 `@mochi-fish/fish-bridge`）的第 33 节 VRChat 通道（MIT 许可，与本仓分开发布；**缺省关闭**，需在身份配置中将 `bridge.features.vrc` 设为 `true`，并放置好 `<DSH_HOME>/vrchat/config.json` 才会启用）：

```text
DSH ── local-bridge（vrc 工具发动作；说话走 im_send vrc:chatbox）
          │ stdin/stdout 的 JSON 行（桥发 op，身体回 ev）
          ▼
   vrc_body.py（身体进程，动作服务器唯一的客户端）
          │ ws://127.0.0.1:8765               │ OSC → 127.0.0.1:9000
          ▼                                    ▼
   WSL 里的动作服务器                     用户开着的 VRChat（桌面模式）
```

桥按如下参数拉起身体子进程（当 `oscIn` 为 `9000` 时桥会自动补上 `--allow-9000`）：

```bash
<body...> --server <motionServer.url> --osc-port <oscIn> --listen-port 0 --loco 0|1 [--allow-9000]
```

桥侧配置文件（`~/.dsh/vrchat/config.json`）中与本仓相关的核心字段示例（请把路径替换为你本机的实际位置）：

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

其余配置项（`riggedAvatars`、`maxMinutes`、`leftRoomMinutes`、`loco` 等）见桥侧文档；`body` 不写时桥会查找缺省位置，建议显式写明。完整 `op` / `ev` 报文与看门狗时序详见 **[`docs/protocol.md`](docs/protocol.md)**。

## 🚀 快速安装与启动

### 一、Windows 侧（身体进程）

1. 准备 **Python 3.13**（3.11 及以上均可），在本仓根目录创建虚拟环境并安装依赖：
   ```powershell
   py -3.13 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. 用**桌面模式**启动 VRChat（启动参数带 `--no-vr`），并在游戏内 Action Menu 打开 **OSC**。若需更换端口，可添加 `--osc=<收>:127.0.0.1:<发>` 并同步修改桥配置中的 `oscIn`。
3. 使用的 Avatar 必须已安装并上传 **Gabriel 的 FBT 骨架**（步骤见 **[`docs/new-avatar.md`](docs/new-avatar.md)**）；未装骨架的 Avatar 无法驱动身体。
4. 若需运行标定与离线比对，还需本机装有 **Node.js**（跑 `tools/*.mjs`）、**Unity**（与 Avatar 工程同版本）及 **Git Bash**。

### 二、WSL 侧（动作服务器）

需要一块可在 WSL 内调用 CUDA 的 **NVIDIA 显卡**，并在 WSL 中安装好 `git` 与 **[uv](https://docs.astral.sh/uv/)**。以下命令均在 WSL 内执行，`<本仓>` 为本仓在 WSL 下的挂载路径（如 `/mnt/c/path/to/vrc-body`）；工作目录缺省为 `~/vrc-body`，可通过环境变量 `VRC_BODY_WSL_HOME` 更改：

1. **拉取钉死提交的上游源码**（ProjectGabriel-Remastered、Kimodo、ARDY）：
   ```bash
   bash <本仓>/wsl/fetch.sh
   ```
2. **创建两个 Python 3.11 虚拟环境**（使用 CUDA 12.6 的 PyTorch 轮子）：
   ```bash
   cd ~/vrc-body
   uv venv .venv-ardy --python 3.11
   uv pip install --python .venv-ardy/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-ardy/bin/python -e ./ardy bitsandbytes websockets

   uv venv .venv-kimodo --python 3.11
   uv pip install --python .venv-kimodo/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-kimodo/bin/python -e ./kimodo bitsandbytes websockets
   ```
   > 已实测组合：`Python 3.11.16`、`torch 2.14.1+cu126`、`bitsandbytes 0.50.2`、`websockets 17.4`、`transformers 5.8.1`（ARDY）/ `5.1.0`（Kimodo）。
3. **下载文本编码器**（约 5.5 GB；下载前请先阅读 [`THIRD-PARTY-NOTICES`](THIRD-PARTY-NOTICES) 中的许可条款）：
   ```bash
   .venv-ardy/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Aero-Ex/KIMODO-Meta3_llm2vec_NF4', local_dir='gabriel/motion_server/text_encoders/llm2vec_nf4')"
   ```
   动作模型权重会在首次启动时自动下载至 `~/vrc-body/hf`（`HF_HOME`）。
4. **安装本仓服务端模块并打补丁**（幂等，可重复执行）：
   ```bash
   bash <本仓>/wsl/install-server.sh
   ```
5. **启动或停止动作服务器**（前台运行；由 Windows 拉起时随 `wsl` 进程存续）：
   ```bash
   bash <本仓>/wsl/server-kimodo.sh 1     # Kimodo，30 fps；参数为大腿扭转，Avatar 带 LLegTW/RLegTW 才给 1
   bash <本仓>/wsl/server-ardy.sh 0       # 或 ARDY core8，20 fps
   bash <本仓>/wsl/server-stop.sh         # 停止服务器
   ```
   服务器仅监听 WSL 内的 `127.0.0.1:8765`（可通过 `MOTION_PORT` 调整）。WSL 缺省将 `localhost` 转发至 Windows，Windows 侧直接连 `ws://127.0.0.1:8765`；若改过 WSL 网络模式请自行确认连通性。
6. **不进 VRChat 先自测**：在 Windows 侧运行 `.venv\Scripts\python tools\ws_check.py`（连接服务器、发一条动作提示、接收 12 秒帧并汇报帧率，**全程不发任何 OSC**）。

> [!TIP]
> 尚未给 Avatar 量制标定表时，服务器会自动回退使用上游重定向算法（`RETARGET_ARM_CALIB=0`），能动但手臂与脚部位置不够准。量表步骤见 **[`docs/new-avatar.md`](docs/new-avatar.md)**，表结构说明见 **[`docs/calib-format.md`](docs/calib-format.md)**。

## 📦 目录结构与环境变量

| 路径 | 职责说明 |
|---|---|
| [`vrc_body.py`](vrc_body.py) | Windows 身体进程（桥的子进程，负责 60 Hz 平滑、聊天框排队与看门狗交还） |
| [`motion_cli.py`](motion_cli.py) | 手动驱动交互控制台（缺省直发 OSC 到 `9000`，**会直接驱动正开着的 VRChat**） |
| [`server/`](server/) | 装入 Gabriel `motion_server` 的引擎与标定模块（`kimodo_engine.py`、`arm_calib.py`）及三个补丁 |
| [`wsl/`](wsl/) | WSL 侧拉取上游、安装补丁、启停服务器与离线重算脚本 |
| [`tools/`](tools/) | 标定、录制动作、离线角度差比对、OSC 观察工具与自动化测试 |
| [`unity/`](unity/) | Unity 编辑器与运行时脚本：建骨架、逐格量表、离线无窗口渲染与实时预览 |
| [`calib/`](calib/) | 两个动作模型的站姿基准（`rest_pose.json`）与合成示例表；你为自有 Avatar 实测的表放此目录，`.gitignore` 默认忽略不进公开仓库 |
| [`bench/`](bench/) | 跑分：动得顺不顺、反应多快、看门狗准不准、标定反解差几度，能和基线比 |
| [`docs/`](docs/) | **[进程间协议](docs/protocol.md)**、**[换 Avatar 与量表指南](docs/new-avatar.md)**、**[标定表格式规范](docs/calib-format.md)** |

**常用环境变量速查**：

- **路径与运行环境**：`VRC_BODY_WSL_HOME`（WSL 工作目录）、`MOTION_SERVER_DIR`（`motion_server` 目录）、`VRC_BODY_CALIB`（标定表路径）、`VRC_BODY_MUSCLE_RANGES`（导出的肌肉范围）、`MOTION_PORT`（动作服务器端口）、`KIMODO_TEXT_ENCODER`（文本编码器目录）、`VRC_BODY_WSL_DISTRO`（Windows 脚本调用的 WSL 发行版）、`UNITY_EXE`（Unity 编辑器路径）。
- **算法与预览调参**：重定向细项开关为 `RETARGET_*`（见 `server/arm_calib.py` 顶部），Kimodo 节奏参数为 `KIMODO_*`（见 `server/kimodo_engine.py`），Unity 预览与渲染参数为 `VRCMOTION_*`（见 `unity/Runtime/MotionPreview.cs`）。

## 🧪 离线比对与测试

### 离线 A/B 角度差比对（不进 VRChat）

调整重定向算法时，可对同一段原始动作离线重算两遍并对比关节角度差：

1. **录制测试动作**：ARDY 使用 `tools/record_motion.py`（`wsl/run.sh record_motion.py <输出> 10 m1`），Kimodo 使用 `wsl/kimodo-record.sh m1 k1`；亦可从运行中的服务器实时录制（`tools/ws_record.py`、`tools/record-frames.mjs`，需服务器开启 `RAW_ROTS=1`，启动脚本缺省已开）。
2. **准备重放数据**：在 WSL 中运行 `bash wsl/prepare-replay.sh <帧目录前缀>`。
3. **执行双跑比对**：在 Windows Git Bash 中运行 `sh tools/ab-round.sh <名字> "RETARGET_XXX=1"`（需设好 `VRCMOTION_PROJECT`、`VRCMOTION_SCENE_PATH`、`VRCMOTION_AVATAR_NAME`）。渲染与比对结果输出至 `renders/`，由 `tools/summary.mjs` 汇总成简表。

### 本地安全自测套件

所有测试仅连接本机模拟桩或非默认测试端口（`18765`、`19010`、`19020`），**绝不触碰真实 VRChat，也绝不往 `9000` 或 `9001` 发包**：

```powershell
# 1. 身体故障注入与看门狗回归测试（自带模拟动作服务器 18765，OSC 发往 19020）
.venv\Scripts\python -B tools\test_vrc_body_faults.py

# 2. 合成标定表加载与反解验证（仅需 numpy）
python -B tools/test_calib_example.py

# 3. 身体 + 本机真实动作服务器联调测试（需先起服务器；OSC 发往 19010）
.venv\Scripts\python -B tools\test_vrc_body.py
```

> 测试用的简易 OSC 接收端按每包一线程处理，机器高负载时偶发漏采单条断言；遇偶发失败请先单独重跑一次确认。

### 跑分

`python bench/run.py`（另需 numpy，一两分钟）真起身体进程，对着本机的假服务器量发送节奏、反应时间、CPU 占用和看门狗，再用合成 avatar 量标定反解的误差；OSC 只发往随机空闲端口，同样不碰 `9000`、`9001`。加 `--compare bench/baseline.json` 看有没有变差。每一项的意思和量不到什么见 **[`bench/README.md`](bench/README.md)**。

## ⚖️ 许可与第三方说明

- **仓库许可（`AGPL-3.0-only` + 第 7 条附加条款）**：本仓按 **[GNU Affero General Public License v3.0 only](LICENSE)** 开源，系 **[HoppouAI/ProjectGabriel-Remastered](https://github.com/HoppouAI/ProjectGabriel-Remastered)** 的衍生作品。依 AGPL-3.0 第 7 条，上游关于 **"Gabriel" 人设名称与身份保护的附加条款**原样适用于本仓（全文见 **[`NOTICE`](NOTICE)**）：不得将基于本代码部署的 AI 命名为 "Gabriel"（或相近名称），亦不得冒充 Gabriel 或 HoppouAI 项目。本仓驱动的角色为「大肥鱼」，与 Gabriel 无关。
- **不随仓分发的第三方代码与权重**：Kimodo、ARDY 源码，动作模型权重（`nvidia/Kimodo-SOMA-RP-v1.2`、`nvidia/ARDY-Core-RP-20FPS-Horizon8`，适用 NVIDIA Open Model License）及文本编码器（`Aero-Ex/KIMODO-Meta3_llm2vec_NF4`，适用 Meta Llama 3 Community License 与可接受使用政策）**均不包含在本仓内**；下载与使用前请仔细阅读 **[`THIRD-PARTY-NOTICES`](THIRD-PARTY-NOTICES)**。驱动所用的 Avatar 及其导出的标定表归 Avatar 所有者所有，不在本仓中分发。
- 本项目为独立社区开源项目，与 DeepSeek、DSH 官方及 VRChat 官方没有任何关联。

## ⭐ Star History

<div align="center">

[![Star History Chart](https://api.star-history.com/svg?repos=mochi-fish/vrc-body&type=Date)](https://star-history.com/#mochi-fish/vrc-body&Date)

</div>

<div align="center">

_借一具桌面里的身体动一动、说句话；出事就立刻把身体还给游戏。_

<br>

<a href="https://github.com/mochi-fish">
  <img src="https://avatars.githubusercontent.com/u/359321332?v=4" width="56" alt="mochi-fish" />
</a>

</div>
