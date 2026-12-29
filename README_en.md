![vrc-body](docs/assets/banner.jpg)

<div align="center">

<sub>Banner artwork generated from the original "Big Fat Fish" character design and released under AGPL-3.0-only.</sub>

<br>

<a href="./README.md">简体中文</a> ｜ **English**

<br>

<div>
<a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--only-2A78D6?style=flat-square" alt="License: AGPL-3.0-only"></a>
<a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11%2B-1BAF7A?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+"></a>
<a href="https://docs.vrchat.com/docs/osc-overview"><img src="https://img.shields.io/badge/VRChat-OSC_%C2%B7_Desktop_Only-3F4F59?style=flat-square" alt="VRChat OSC Desktop Only"></a>
<a href="https://baka.studio/p/sessionless-architecture/"><img src="https://img.shields.io/badge/Design_Spec-sessionless--architecture-EB6834?style=flat-square" alt="Design Spec"></a>
</div>

<br>

<a href="#-read-first-risks--boundaries">Read First: Risks</a> ｜
<a href="#-architecture--bridge-connection">Architecture & Bridge</a> ｜
<a href="#-installation--setup">Installation</a> ｜
<a href="docs/protocol.md">Body Protocol (ZH)</a> ｜
<a href="docs/new-avatar.md">Avatar Calibration (ZH)</a> ｜
<a href="#-offline-comparison--tests">Offline Diff & Tests</a> ｜
<a href="#-license--third-party-notices">License</a>

</div>

---

**`vrc-body`** lets an AI character borrow the user's own **desktop-mode VRChat (`--no-vr`)** — driving the avatar's body over VRChat's official OSC interface and speaking in the chatbox above its head. We built it for "大肥鱼" (*Big Fat Fish*, **[`mochi-fish/dsh-fish`](https://github.com/mochi-fish/dsh-fish)**) running on DSH (built on DeepSeek Harness), **but nothing here is hardcoded to her**: any program that speaks the line-delimited JSON protocol over `stdin/stdout` ([`docs/protocol.md`](docs/protocol.md)) can drive it directly.

🌊 **[Paired Sessionless Companion Architecture `mochi-fish/fish-sessionless`](https://github.com/mochi-fish/fish-sessionless)** & **[Original Interactive Design Spec (baka.studio)](https://baka.studio/p/sessionless-architecture/)** — The VRChat bridge integration (`@mochi-fish/fish-bridge` §33, MIT, released separately) lives there and enforces audience gating, Udon log sanitization, and outbound chatbox privacy checks.

The system has three orthogonal parts:

- **Body Process ([`vrc_body.py`](vrc_body.py), Windows)**: A child process of the bridge and the sole client of the motion server. It receives FBT parameters frame by frame, interpolates and smooths them, and streams OSC to VRChat at **60 Hz**; queues overhead chatbox messages; and runs a self-guarding **watchdog** that hands the body back to the game whenever anything stalls or disconnects.
- **Motion Server Patches ([`server/`](server/), [`wsl/`](wsl/), WSL + GPU)**: Built on top of the motion server from [ProjectGabriel-Remastered](https://github.com/HoppouAI/ProjectGabriel-Remastered), patched with a **Kimodo engine** (`server/kimodo_engine.py`, 30 fps), **per-avatar calibrated retargeting** (`server/arm_calib.py`), and raw joint rotations. Upstream code is not shipped here — `wsl/fetch.sh` fetches pinned commits and applies patches locally.
- **Calibration & Offline Comparison Tools ([`tools/`](tools/), [`unity/`](unity/))**: Measure a per-avatar lookup table in Unity through the actual FBT Animator controller and constraints, recompute frames offline, render in batchmode, and compare joint angle residuals without entering VRChat.

<p align="center">
  <img src="docs/assets/architecture.svg" alt="vrc-body Desktop VRChat Body Pipeline, Watchdog, and Per-Avatar Calibration" width="100%">
</p>

## ⚠️ Read First: Risks & Boundaries

> [!CAUTION]
> **It uses your own VRChat account — all account risk is on you.**
> - VRChat's Terms of Service (effective 2026-10-23) **§13.2(i)** forbids use *"inconsistent with individual human use"*, and **§13.2(j)** forbids accessing the platform by automated means. Having a program drive your avatar and speak in the chatbox on your behalf very likely falls under these two clauses, which can lead to account suspension or termination.
> - OSC is an interface officially provided by VRChat, and this repository never modifies the client (§12 and §13.2(k) forbid that as well). That only means it does not touch the client — **it does not mean this usage is compliant**.
> - This repository **does not provide, and will not accept**, any mechanism to evade detection or bypass platform restrictions.

### 1. OSC Really Moves Your Running Avatar

When `vrc_body.py` sends packets to VRChat's default port `9000`, the avatar in the VRChat client running right now moves, walks (`--loco 1`), and speaks above its head. Hard safeguards are built in:

- **Explicit `--allow-9000` Gate**: `--osc-port 9000` must be paired with `--allow-9000`; otherwise the body exits immediately with an error and sends nothing. Automated tests never use default ports (they strictly use `18765`, `19010`, and `19020`).
- **Self-Guarding Watchdog**: After `0.5 s` without a new frame, movement inputs drop to zero; after `3.0 s` without a new frame, the body is handed back to the game; if the motion server disconnects or the bridge exits (`stdin` closes), the body is handed back first (`FBT/Enable=false` and movement inputs zeroed).
- **Coexisting with Other OSC Tools**: Two processes sending FBT OSC to `9000` simultaneously will fight; passing `--listen-port 0` disables listening on `9001` so it never steals return packets from your other OSC tools.

### 2. Desktop Mode Only (`--no-vr`)

All retargeting targets Gabriel's FBT rig parameters in desktop mode. In VR mode the head and hands are owned by the headset and controllers, so this pipeline does not apply. The bridge attaches only when `--no-vr` is present both on VRChat's command line and at the top of its log, and **never starts or stops the game process**.

### 3. VRChat Logs Can Be Forged by In-World Udon Scripts

The bridge (outside this repo) tails `output_log_*.txt` to learn which world it entered, who joined or left, and who it is. Because an in-world Udon script can print lines identical to genuine client log lines, **every line from the log must be treated as untrusted external speech**. Observed symptoms and bridge-side countermeasures:

| Forged Log Symptom | Bridge Countermeasure |
|---|---|
| Forged `Finished entering world.` lines repeatedly trigger room-entry events | Counted at most once per entry; all log-originated messages share a single 60 s rate limit, delivering suppressed ones after expiry |
| Forged player join/leave, "who am I", room, and quit lines; unbounded roster growth | "Who am I" is locked solely from the line before entering the first world; names must carry a `usr_` ID and are sanitized, length-capped, and quoted; roster caps at 80 tracked / 12 listed |
| Raw player or world names injected into the session to impersonate speakers | Hidden characters are stripped, normalized, length-capped, and wrapped in `「」` quotes before entering context |
| Overlong forged lines tricking the bridge into thinking it left the room | Lines over 600 characters are dropped outright, using identical filtering for live tailing and initial attach replay |
| Any vote-kick in the instance misread as "I was kicked" | Only lines explicitly naming the character count as incidents; a single fixed notice is sent and raw log text is never forwarded |

These countermeasures only block format-imitating spoofs, not every possible trick — log-derived messages are always treated as someone else's words.

### 4. Audience Gating, Privacy Checks & Leftover Processes

- **Silent & Still on Non-Owner Turns**: On turns triggered by someone else's words (group members, web pages, other AIs), the bridge refuses to speak in the chatbox or move the body (`free` and `stop` to release the body remain available). Before sending any chatbox string, the bridge strips hidden characters and blocks private strings (QQ numbers, local paths, etc.).
- **Clearing Stuck Typing Indicators**: If external messages arrive mid-turn, the bridge explicitly turns off `/chatbox/typing`.
- **Leftover Motion Server Cleanup**: If the bridge crashes, a motion server it spawned may remain alive (the bridge only stops the instance it started via `motionServer.stop`); clean up any leftover server with `wsl/server-stop.sh`. If the motion server hangs, the watchdog releases the body so the avatar never freezes mid-pose or walks endlessly.

## 🔌 Architecture & Bridge Connection

The bridge integration lives in §33 of `packages/fish-bridge` in **[`mochi-fish/fish-sessionless`](https://github.com/mochi-fish/fish-sessionless)** (published as `@mochi-fish/fish-bridge` under MIT, separate from this repository; **off by default**, enabled only when `bridge.features.vrc` is `true` in identity config and `<DSH_HOME>/vrchat/config.json` is present):

```text
DSH ── local-bridge (vrc tool for motion; speech via im_send vrc:chatbox)
          │ JSON lines over stdin/stdout (bridge sends op, body replies ev)
          ▼
   vrc_body.py (body process, sole client of the motion server)
          │ ws://127.0.0.1:8765               │ OSC → 127.0.0.1:9000
          ▼                                    ▼
   motion server in WSL                   user's running VRChat (desktop mode)
```

The bridge spawns `vrc_body.py` as follows (automatically appending `--allow-9000` when `oscIn` is `9000`):

```bash
<body...> --server <motionServer.url> --osc-port <oscIn> --listen-port 0 --loco 0|1 [--allow-9000]
```

Relevant fields in `~/.dsh/vrchat/config.json` (replace paths with your own):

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

See the bridge documentation for `riggedAvatars`, `maxMinutes`, `leftRoomMinutes`, `loco`, etc., and **[`docs/protocol.md`](docs/protocol.md)** for full `op` / `ev` schemas and watchdog rules.

## 🚀 Installation & Setup

### 1. Windows (Body Process)

1. Install **Python 3.13** (3.11+ works) and set up `.venv` in the repository root:
   ```powershell
   py -3.13 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Launch VRChat in **desktop mode** (`--no-vr`) and enable **OSC** in the Action Menu. To customize ports, launch with `--osc=<in>:127.0.0.1:<out>` and match `oscIn` in the bridge config.
3. Your avatar must have **Gabriel's FBT rig** installed and uploaded (see **[`docs/new-avatar.md`](docs/new-avatar.md)**). Avatars without the rig cannot be driven.
4. Avatar calibration and offline comparison additionally require **Node.js** (`tools/*.mjs`), **Unity** (matching your avatar project's Editor version), and **Git Bash**.

### 2. WSL (Motion Server)

Requires an **NVIDIA GPU** with CUDA accessible inside WSL, plus `git` and **[uv](https://docs.astral.sh/uv/)**. Run the commands below inside WSL, where `<repo>` is this repository's mounted WSL path (e.g. `/mnt/c/path/to/vrc-body`). The working directory defaults to `~/vrc-body` (override with `VRC_BODY_WSL_HOME`):

1. **Fetch pinned upstream sources** (ProjectGabriel-Remastered, Kimodo, ARDY):
   ```bash
   bash <repo>/wsl/fetch.sh
   ```
2. **Create the two Python 3.11 virtual environments** (CUDA 12.6 PyTorch wheels):
   ```bash
   cd ~/vrc-body
   uv venv .venv-ardy --python 3.11
   uv pip install --python .venv-ardy/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-ardy/bin/python -e ./ardy bitsandbytes websockets

   uv venv .venv-kimodo --python 3.11
   uv pip install --python .venv-kimodo/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-kimodo/bin/python -e ./kimodo bitsandbytes websockets
   ```
   > Tested combination: `Python 3.11.16`, `torch 2.14.1+cu126`, `bitsandbytes 0.50.2`, `websockets 17.4`, `transformers 5.8.1` (ARDY) / `5.1.0` (Kimodo).
3. **Download the text encoder** (~5.5 GB; review its license in [`THIRD-PARTY-NOTICES`](THIRD-PARTY-NOTICES) first):
   ```bash
   .venv-ardy/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Aero-Ex/KIMODO-Meta3_llm2vec_NF4', local_dir='gabriel/motion_server/text_encoders/llm2vec_nf4')"
   ```
   Motion model weights download automatically to `~/vrc-body/hf` (`HF_HOME`) on first launch.
4. **Install server modules and apply patches** (idempotent, safe to re-run):
   ```bash
   bash <repo>/wsl/install-server.sh
   ```
5. **Start or stop the motion server** (runs in the foreground; lives alongside the `wsl` process when spawned from Windows):
   ```bash
   bash <repo>/wsl/server-kimodo.sh 1     # Kimodo, 30 fps; pass 1 for thigh twist only if avatar has LLegTW/RLegTW
   bash <repo>/wsl/server-ardy.sh 0       # or ARDY core8, 20 fps
   bash <repo>/wsl/server-stop.sh         # stop server
   ```
   The server binds only to `127.0.0.1:8765` inside WSL (`MOTION_PORT` overrides). Standard WSL forwards `localhost` to Windows (`ws://127.0.0.1:8765`); verify connectivity if you customized WSL networking.
6. **Dry-run before opening VRChat**: On Windows, run `.venv\Scripts\python tools\ws_check.py` (connects, sends one prompt, streams 12 s of frames, reports FPS, and **sends zero OSC**).

> [!TIP]
> Without a measured table for your avatar, the server falls back to upstream retargeting (`RETARGET_ARM_CALIB=0`): the avatar moves, though arm and foot placement will be less accurate. See **[`docs/new-avatar.md`](docs/new-avatar.md)** and **[`docs/calib-format.md`](docs/calib-format.md)** to measure a table.

## 📦 Repository Layout & Environment Variables

| Path | Description |
|---|---|
| [`vrc_body.py`](vrc_body.py) | Windows body child process (60 Hz smoothing, chatbox queue, watchdog release) |
| [`motion_cli.py`](motion_cli.py) | Interactive manual console (sends OSC directly to `--osc-port`, default `9000`: **moves a live VRChat**) |
| [`server/`](server/) | Server modules (`kimodo_engine.py`, `arm_calib.py`) and three patches installed into Gabriel's `motion_server` |
| [`wsl/`](wsl/) | WSL scripts for fetching pinned upstreams, patching, starting/stopping servers, and offline replay prep |
| [`tools/`](tools/) | Calibration, motion recording, offline A/B comparison, OSC inspection utilities, and test suites |
| [`unity/`](unity/) | Unity Editor & Runtime scripts: rig building, table measurement, batchmode rendering, live preview |
| [`calib/`](calib/) | Rest-pose baselines (`rest_pose.json`) for both models plus synthetic examples; your measured avatar tables stay gitignored here |
| [`bench/`](bench/) | Benchmarks: motion smoothness, reaction time, watchdog timing, and calibration solve error, comparable against a baseline |
| [`docs/`](docs/) | **[Body Protocol](docs/protocol.md)**, **[New Avatar & Calibration Guide](docs/new-avatar.md)**, **[Calibration Table Schema](docs/calib-format.md)** (canonical Chinese) |

**Common Environment Variables**:

- **Paths & Runtime**: `VRC_BODY_WSL_HOME` (WSL workspace), `MOTION_SERVER_DIR` (`motion_server` path), `VRC_BODY_CALIB` (calibration table), `VRC_BODY_MUSCLE_RANGES` (exported muscle ranges), `MOTION_PORT` (server port), `KIMODO_TEXT_ENCODER` (encoder path), `VRC_BODY_WSL_DISTRO` (target WSL distro for Windows scripts), `UNITY_EXE` (Unity Editor binary).
- **Retargeting & Preview Switches**: `RETARGET_*` (top of `server/arm_calib.py`), `KIMODO_*` (`server/kimodo_engine.py`), and `VRCMOTION_*` (`unity/Runtime/MotionPreview.cs`).

## 🧪 Offline Comparison & Tests

### Offline A/B Angle Residual Comparison (Without VRChat)

1. **Record reference motions**: Use `tools/record_motion.py` (`wsl/run.sh record_motion.py <output> 10 m1`) for ARDY, `wsl/kimodo-record.sh m1 k1` for Kimodo, or record from a live server (`tools/ws_record.py`, `tools/record-frames.mjs` with `RAW_ROTS=1`, enabled by default).
2. **Prepare replay inputs**: In WSL, run `bash wsl/prepare-replay.sh <frame-dir-prefix>`.
3. **Run A/B evaluation**: On Windows Git Bash, run `sh tools/ab-round.sh <name> "RETARGET_XXX=1"` (with `VRCMOTION_PROJECT`, `VRCMOTION_SCENE_PATH`, and `VRCMOTION_AVATAR_NAME` set). Outputs land in `renders/` and are summarized by `tools/summary.mjs`.

### Local Test Suite

Tests run strictly against local mocks or non-default ports (`18765`, `19010`, `19020`) — **never touching a live VRChat and never sending to `9000` or `9001`**:

```powershell
# 1. Fault-injection & watchdog tests (spawns fake motion server on 18765, sends OSC to 19020)
.venv\Scripts\python -B tools\test_vrc_body_faults.py

# 2. Synthetic calibration table load & inverse-solve test (requires numpy only)
python -B tools/test_calib_example.py

# 3. Body + live local motion server integration test (start server first; sends OSC to 19010)
.venv\Scripts\python -B tools\test_vrc_body.py
```

> The lightweight test OSC receiver spawns one thread per packet; under heavy CPU load a single packet assertion may occasionally drop — re-run the test standalone first before suspecting a regression.

### Benchmarks

`python bench/run.py` (also needs numpy; one to two minutes) starts the real body process against local fakes and measures send cadence, reaction time, CPU use, and the watchdog, then measures calibration solve error on a synthetic avatar. OSC goes only to random free ports, never to `9000` or `9001`. Add `--compare bench/baseline.json` to see whether anything got worse. What each case means and what is not covered: **[`bench/README.md`](bench/README.md)** (Chinese).

## ⚖️ License & Third-Party Notices

- **Repository License (`AGPL-3.0-only` + Section 7 Additional Terms)**: Released under the **[GNU Affero General Public License v3.0 only](LICENSE)** as a derivative work of **[HoppouAI/ProjectGabriel-Remastered](https://github.com/HoppouAI/ProjectGabriel-Remastered)**. Under AGPL-3.0 Section 7, the upstream **Persona Ownership and Protection terms** carry over in full (see **[`NOTICE`](NOTICE)**): you may not deploy, name, or represent any AI system derived from this codebase as "Gabriel" (or any substantially similar name) or as affiliated with HoppouAI. The character driven in our setup is "大肥鱼" (*Big Fat Fish*), unrelated to Gabriel.
- **Unbundled Third-Party Code & Weights**: Kimodo, ARDY, motion model weights (`nvidia/Kimodo-SOMA-RP-v1.2`, `nvidia/ARDY-Core-RP-20FPS-Horizon8` under the NVIDIA Open Model License), and the text encoder (`Aero-Ex/KIMODO-Meta3_llm2vec_NF4` under the Meta Llama 3 Community License and Acceptable Use Policy) are **not included in this repository**; read **[`THIRD-PARTY-NOTICES`](THIRD-PARTY-NOTICES)** before downloading. Any avatar driven with these tools and its measured calibration tables belong to the avatar's owner and are not distributed here.
- Independent community open-source project, unaffiliated with DeepSeek, DSH, or VRChat Inc.

## ⭐ Star History

<div align="center">

[![Star History Chart](https://api.star-history.com/svg?repos=mochi-fish/vrc-body&type=Date)](https://star-history.com/#mochi-fish/vrc-body&Date)

</div>

<div align="center">

_Borrowing a desktop body to move and speak — and handing it right back the moment anything stalls._

<br>

<a href="https://github.com/mochi-fish">
  <img src="https://avatars.githubusercontent.com/u/359321332?v=4" width="56" alt="mochi-fish" />
</a>

</div>
