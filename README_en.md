# vrc-body

[中文](README.md) | English

Lets an AI character borrow the user's own **desktop-mode VRChat**: it moves the avatar's body over OSC and talks in the chatbox above its head. We wrote it for 大肥鱼 ("Big Fat Fish"), a character running in DSH, but nothing here is specific to her: any program that speaks the protocol below can drive it.

It has three parts:

- **Body** (`vrc_body.py`, Windows): a child process of the bridge. It receives FBT parameters frame by frame from the motion server, smooths them and sends them to VRChat over OSC at 60 Hz; it queues chatbox messages; it has a watchdog that hands the body back to the game when something goes wrong.
- **Motion server** (WSL, GPU): the motion server from [ProjectGabriel-Remastered](https://github.com/HoppouAI/ProjectGabriel-Remastered), plus this repo's patches: a Kimodo engine (`server/kimodo_engine.py`), per-avatar calibrated retargeting (`server/arm_calib.py`), and raw data with rotations. This repo does not ship its code; it is fetched at a pinned commit and then patched.
- **Calibration and comparison tools** (`tools/`, `unity/`): measure a table for an avatar in Unity, recompute offline, render, and compare angle differences.

License: AGPL-3.0-only. This is a derivative work of ProjectGabriel-Remastered and carries the additional terms under section 7 from the upstream NOTICE (see `NOTICE`). Kimodo, ARDY, the model weights and the text encoder are not included in this repo; see `THIRD-PARTY-NOTICES`.

## Read first: risks

**It uses your own VRChat account.**

- VRChat's Terms of Service (the version effective 2026-10-23) §13.2(i) forbids use "inconsistent with individual human use", and §13.2(j) forbids accessing the platform by automated means. Having a program drive your avatar and talk in the chatbox for you very likely falls under these two clauses. The consequence can be suspension or termination of the account, and that is on you.
- OSC is an interface VRChat provides officially, and this repo does not modify the client (§12 and §13.2(k) forbid that too). That only says it does not touch the client; it does not say this use is compliant.
- This repo does not provide, and will not accept, any way to evade detection or get around restrictions.

**OSC really moves your avatar.** When the body sends to VRChat's default port 9000, the avatar in the VRChat that is running right now moves, walks (`--loco 1`) and talks above its head. Therefore:

- `--osc-port 9000` must be accompanied by `--allow-9000`; otherwise the body exits with an error and sends nothing. Tests always use other ports (this repo's tests use 18765, 19010 and 19020).
- The body guards itself: after 0.5 s without a new frame, movement inputs go to zero; after 3 s without a new frame, the body is handed back to the game; when the motion server disconnects or the bridge goes away (stdin closes), it hands the body back first. Handing back means `FBT/Enable=false` and movement inputs zeroed.
- If another process is also sending OSC to 9000, they will fight; `--listen-port 0` does not listen on 9001, so it does not steal packets from the user's other OSC tools.

**Desktop mode only.** The motion is derived for Gabriel's FBT rig parameters in desktop mode. In VR mode the head and hands belong to the headset and controllers, so it does not apply. The bridge only attaches when `--no-vr` is present both on VRChat's command line and at the start of its log; it does not attach in VR mode, and it never starts or stops the game process.

**VRChat's log can be forged by Udon scripts in a world.** The bridge (not in this repo) reads `output_log_*.txt` to learn which room it is in, who arrived and who it is. A world script can write lines identical to real ones into the same log, so everything in the log has to be treated as written by someone else. Symptoms we found and the bridge's countermeasures:

| Symptom | Countermeasure |
|---|---|
| Forged `Finished entering world.` lines trigger "entered the room" over and over | Counted once per room entry; all log-originated messages share one interval (60 s), and suppressed ones are delivered when it expires |
| Forged player join/leave, "who am I", room and quit lines; an unbounded roster | "Who am I" is taken only from the line before entering the first room; names must carry a `usr_` id and are cleaned, length-capped and quoted; the roster keeps at most 80 people and lists 12 |
| Player and world names go into the character's session verbatim and can impersonate someone speaking | Names have hidden characters stripped, are normalized, length-capped and wrapped in 「」 before being sent |
| Overlong forged lines make the bridge believe it is no longer in a room and leave | Lines longer than 600 characters are ignored entirely, with the same filter for live reading and for replay on attach |
| Any vote-kick in the room is taken as "I was kicked" | Only lines about the character itself count as incidents; only one fixed sentence is sent and the original text is never forwarded |

These countermeasures only stop forgeries that "follow the log format"; they cannot stop every trick. Messages that come from the log are always treated as someone else's words.

Other body-related notes:

- In a turn triggered by someone else's words (group members, web pages, other AIs), the bridge does not speak for the character or move the body (`free` and `stop`, which hand the body back, still work). Before a chatbox message is sent the bridge checks it for private data (QQ numbers, local paths and the like), after stripping hidden characters.
- "Typing" may stay lit after someone else's words come in later; the bridge turns it off in those turns.
- A motion server started by the bridge may be left running if the bridge dies (crashes): the bridge only stops the one it started (`motionServer.stop`); stop a leftover one with `wsl/server-stop.sh`.
- When the motion server hangs, the watchdog hands the body back, so it does not freeze or keep walking.

## How it connects to the bridge

The bridge is the VRChat section (section 33) of `packages/fish-bridge` in [mochi-fish/fish-sessionless](https://github.com/mochi-fish/fish-sessionless), published on npm as `@mochi-fish/fish-bridge` (MIT, released separately from this repo; off by default, enabled by setting `bridge.features.vrc` to `true` in the identity config and placing `<DSH_HOME>/vrchat/config.json`). The pieces connect like this:

```
DSH ── local-bridge (vrc tool; speech goes through im_send vrc:chatbox)
          │ JSON lines over stdin/stdout (bridge sends op, body replies ev)
          ▼
   vrc_body.py (body, the motion server's only client)
          │ ws://127.0.0.1:8765               │ OSC → 127.0.0.1:9000
          ▼                                    ▼
   motion server in WSL                   the user's VRChat (desktop mode)
```

The bridge starts the body like this:

```
<body...> --server <motionServer.url> --osc-port <oscIn> --listen-port 0 --loco 0|1 [--allow-9000]
```

When `oscIn` is 9000 the bridge adds `--allow-9000` itself. The protocol (op, ev, watchdog) is in `docs/protocol.md`.

The entries of the bridge config (`~/.dsh/vrchat/config.json`) that concern this repo; replace the paths with your own:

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

For the other entries (`riggedAvatars`, `maxMinutes`, `leftRoomMinutes`, `loco` and so on) see the bridge's documentation. If `body` is omitted the bridge looks in a default location; better to set it explicitly.

## Installation

### Windows (body)

1. Python 3.13 (3.11 or later should work), in the repo root:
   ```
   py -3.13 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Start VRChat in desktop mode (launch option `--no-vr`) and enable OSC in the Action Menu. To change ports add `--osc=<in>:127.0.0.1:<out>` and change the bridge's `oscIn` to match.
3. The avatar must have Gabriel's FBT rig installed (`docs/new-avatar.md`) and be uploaded. An avatar without the rig cannot be moved by the body.
4. Calibration and comparison also need Node.js (`tools/*.mjs`), Unity (the same version as the avatar project) and Git Bash.

### WSL (motion server)

You need an NVIDIA GPU with CUDA usable inside WSL, plus `git` and [uv](https://docs.astral.sh/uv/). Run the following inside WSL; `<repo>` is this repo's path as seen from WSL (for example `/mnt/c/path/to/vrc-body`). The working directory defaults to `~/vrc-body`; change it with the environment variable `VRC_BODY_WSL_HOME`.

1. Fetch the upstream code (ProjectGabriel-Remastered, Kimodo, ARDY, all pinned to tested commits):
   ```
   bash <repo>/wsl/fetch.sh
   ```
2. Create two venvs (Python 3.11, torch from the CUDA 12.6 wheels):
   ```
   cd ~/vrc-body
   uv venv .venv-ardy --python 3.11
   uv pip install --python .venv-ardy/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-ardy/bin/python -e ./ardy bitsandbytes websockets
   uv venv .venv-kimodo --python 3.11
   uv pip install --python .venv-kimodo/bin/python torch --index-url https://download.pytorch.org/whl/cu126
   uv pip install --python .venv-kimodo/bin/python -e ./kimodo bitsandbytes websockets
   ```
   The combination we tested: Python 3.11.16, torch 2.14.1+cu126, bitsandbytes 0.50.2, websockets 17.4, transformers 5.8.1 (ARDY) / 5.1.0 (Kimodo).
3. Download the text encoder (about 5.5 GB; read its license in `THIRD-PARTY-NOTICES` first):
   ```
   .venv-ardy/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Aero-Ex/KIMODO-Meta3_llm2vec_NF4', local_dir='gabriel/motion_server/text_encoders/llm2vec_nf4')"
   ```
   The motion model weights are downloaded automatically to `~/vrc-body/hf` (`HF_HOME`) on first start.
4. Install this repo's server code into motion_server and apply the patches (safe to run repeatedly):
   ```
   bash <repo>/wsl/install-server.sh
   ```
5. Start the server (runs in the foreground; when started from Windows, the server lives as long as the wsl process does):
   ```
   bash <repo>/wsl/server-kimodo.sh 1     # Kimodo, 30 fps; the argument is thigh twist, give 1 only if the avatar has LLegTW/RLegTW
   bash <repo>/wsl/server-ardy.sh 0       # or ARDY core8, 20 fps
   bash <repo>/wsl/server-stop.sh         # stop
   ```
   The server only listens on 127.0.0.1:8765 inside WSL (`MOTION_PORT` changes the port). By default WSL forwards localhost to Windows, so the Windows side connects to `ws://127.0.0.1:8765`; if you changed WSL's networking mode, check this yourself.
6. Self-test before entering VRChat: on the Windows side run `.venv\Scripts\python tools\ws_check.py` (connects, sends one prompt, receives frames for 12 s, reports the frame rate, sends no OSC).

Without a measured table for the avatar, the server uses the upstream retargeting (`RETARGET_ARM_CALIB=0`): it moves, but arm and foot positions are inaccurate. How to measure a table is in `docs/new-avatar.md`, and the table format is in `docs/calib-format.md`.

## Layout

| Path | What it is |
|---|---|
| `vrc_body.py` | The body process (the bridge's child process) |
| `motion_cli.py` | Interactive console for manual driving (sends OSC directly to `--osc-port`, default 9000: it moves the VRChat that is running) |
| `server/` | Code installed into Gabriel's motion_server, and three patches |
| `wsl/` | Scripts in WSL for fetching upstream, installing the server code, starting and stopping the server, and offline recomputation |
| `tools/` | Scripts for calibration, recording motion, offline comparison and watching OSC, plus the tests |
| `unity/` | Unity editor scripts: building the rig, measuring tables, offline rendering, live preview |
| `calib/` | Rest-pose data for the two motion models and a synthetic example table; put your own table here, it is not committed |
| `docs/` | Protocol, table format, switching avatars |

Common environment variables: `VRC_BODY_WSL_HOME` (WSL working directory), `MOTION_SERVER_DIR` (motion_server directory), `VRC_BODY_CALIB` (table), `VRC_BODY_MUSCLE_RANGES` (muscle ranges), `MOTION_PORT` (server port), `KIMODO_TEXT_ENCODER` (text encoder directory), `VRC_BODY_WSL_DISTRO` (which WSL distribution the Windows-side scripts use), `UNITY_EXE` (Unity editor). The retargeting switches are `RETARGET_*` (top of `server/arm_calib.py`), Kimodo's pacing is `KIMODO_*` (`server/kimodo_engine.py`), and the Unity side uses `VRCMOTION_*` (`unity/Runtime/MotionPreview.cs`).

## Offline comparison

When changing the retargeting algorithm, compute the same motion twice and compare angle differences, without entering VRChat:

1. Record test motion: ARDY with `tools/record_motion.py` (`wsl/run.sh record_motion.py <output> 10 m1`), Kimodo with `wsl/kimodo-record.sh m1 k1`; or record from a running server (`tools/ws_record.py`, `tools/record-frames.mjs`; the server needs `RAW_ROTS=1`, which the start scripts enable by default).
2. `bash wsl/prepare-replay.sh <frame directory prefix>`
3. On the Windows side: `sh tools/ab-round.sh <name> "RETARGET_XXX=1"`, with `VRCMOTION_PROJECT`, `VRCMOTION_SCENE_PATH` and `VRCMOTION_AVATAR_NAME` set. Results go to `renders/`; `tools/summary.mjs` collects them into a short table.

## Tests

They only use fake or local things, never touch a real VRChat, and never send to 9000 or 9001.

```
# Body behaviour when things go wrong: starts its own fake motion server (18765), OSC goes to 19020
.venv\Scripts\python -B tools\test_vrc_body_faults.py

# Whether the synthetic table loads and solves back (needs only numpy)
python -B tools/test_calib_example.py

# Body + a real local motion server (start the server first; OSC goes to 19010)
.venv\Scripts\python -B tools\test_vrc_body.py
```

The tests' OSC receiver handles each packet on its own thread, so on a busy machine an OSC assertion is occasionally missed; rerun it on its own first, and only look at the code if it still fails.
