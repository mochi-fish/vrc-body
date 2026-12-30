# 身体和桥之间的协议

`vrc_body.py` 是一个单独的进程。桥把它当子进程起，用 stdin / stdout 传 JSON，一行一条。桥发的叫 op，身体回的叫 ev。身体的 stderr 只写日志，桥不解析。

## 启动参数

```
python vrc_body.py --server ws://127.0.0.1:8765 --osc-port 9000 --listen-port 0 --loco 0 --allow-9000
```

| 参数 | 意思 |
|---|---|
| `--server` | 动作服务器的 websocket 地址，缺省 `ws://127.0.0.1:8765` |
| `--osc-host` | VRChat 所在的主机，缺省 `127.0.0.1` |
| `--osc-port` | 必填，身体这边没有缺省。VRChat 收 OSC 的端口（VRChat 启动参数 `--osc=<收>:<主机>:<发>` 的第一个数；VRChat 自己的缺省是 9000） |
| `--listen-port` | 必填，身体这边没有缺省。VRChat 发回来的端口（`--osc` 的最后一个数；VRChat 自己的缺省是 9001）。给 0 就不听：接在用户自己那台上时用不着，听了还会抢掉用户别的 OSC 工具的包 |
| `--loco` | 1：动作里的走动真的推着角色在世界里走（`/input/Vertical` 等）；0：原地做 |
| `--allow-9000` | `--osc-port 9000` 时必须明确给。不给就报 `osc-port 9000 refused` 退出，什么都不发：测试或者配错时不会动到正开着的 VRChat |

## 桥 → 身体（op）

| op | 字段 | 做什么 |
|---|---|---|
| `do` | `motion`（英文动作描述），`once`，`seconds` | 让动作服务器生成这个动作。`once` 做一次；`seconds` 做几秒后回站姿；都没有就一直做 |
| `steps` | `steps`（字符串数组），`seconds_each` | 按顺序做几个动作 |
| `stop` | | 回到生成的站姿，身体还是这里在驱动 |
| `free` | | 身体交还给游戏：动作服务器暂停，`FBT/Enable` 关掉，移动输入归零 |
| `chatbox` | `id`，`text`，`gap` | 头顶聊天框发一条（`/chatbox/input`，立即发、不弹键盘、不响提示音）。排队发，发完等 `gap` 秒（至少 1.5）再发下一条 |
| `typing` | `on` | 聊天框的「正在输入」 |
| `mute` | | 确认麦是关的。不知道当前状态时不去按（按了反而可能打开） |
| `status` | | 回一条 `status` |
| `quit` | | 交还身体，退出 |

## 身体 → 桥（ev）

| ev | 字段 | 什么时候 |
|---|---|---|
| `ready` | `osc_port`，`listen_port`，`loco` | 起来了。一开始身体是游戏自己的 |
| `server` | `up`，`fps`，`model` / `error` | 动作服务器连上、断开 |
| `doing` | `motion` `once` `seconds` / `steps` / `stopped` / `free`、`reason` | 开始做、回站姿、交还。`reason` 是 `stall`（几秒没新帧）或 `server`（服务器断了） |
| `chatbox_sent` | `id` | 这一条聊天框发出去了。没发出去的不回这个，回 `error` |
| `avatar` | `id` | 换了 avatar（要 `--listen-port` 不是 0） |
| `mute` | `muted`，`reported` | 麦的状态 |
| `seated` | `on` | 坐进了椅子之类的地方 |
| `status` | `mode` `motion` `once` `enabled` `server` `frame_age` `avatar` `muted` `seated` `chat_queue` | 回 `status` |
| `error` | `op`，`id`，`message` | 出错（不是 JSON、不认得的 op、服务器没连上、OSC 发不出去等）。`id` 只有 `op` 是 `chatbox` 时才有，是没发出去的那一条 |
| `bye` | | 退出前最后一条 |

## 身体自己守的几条

- 驱动着的时候每秒补发一次 `FBT/Enable`。
- 看门狗：0.5 秒没有新帧，移动输入归零；3 秒没有新帧，身体交还给游戏（`doing` 带 `reason: stall`）；第一帧之前最多等 10 秒。这样交还以后那条连接就不用了，断开重连一次（服务器冻住、2 秒没回话就硬断），连上之前的 `do`、`steps` 回 `error`。
- 帧里混进不是数的数（NaN、无穷大）：整帧不要，当没来过，上面的看门狗照样算。
- 动作服务器断开：身体交还（`reason: server`），服务器回来以后重新连上，但不自己接着做原来的动作。
- stdin 断了（桥没了）：交还身体、退出。不能没人管的时候还在动。
- 交还的时候发 `FBT/Enable=false`、移动输入归零，之后 30 秒里每秒补发一次（游戏卡住时发的包会丢）。进程退出以后就补不了了。
- OSC 发不出去（网断了）：当丢了包，接着发，30 秒最多报一次 `error`。聊天框的话不补发，所以每一条没发出去的都另外回一条 `error`，带它的 `id`。
- 发送、连服务器、聊天框这几个循环里哪个碰上没料到的错：交还身体、退出，退出码 1。桥看到退出会重起一个。

## 动作服务器那一边

身体是动作服务器唯一的客户端。服务器连上先发 `hello`（`backend`、`model`、`fps`），之后每帧发 `frame`（`t`、`params` 是 FBT 参数、`--raw` 时带原始关节）。身体发 `prompt`、`sequence`、`stop`、`pause`、`reset`、`floor`。这些是 ProjectGabriel-Remastered 的 motion server 定的；Kimodo 补丁之后 `hello` 里的 `backend` 仍报 `ardy`（客户端的手势、寻路按这个名字开关），`fps` 是 30。

## OSC

发给 VRChat：`/avatar/parameters/FBT/*`（Gabriel 的骨架参数，60 Hz 平滑），`/input/Vertical`、`/input/Horizontal`、`/input/LookHorizontal`、`/input/Run`（`--loco 1` 时），`/input/Voice`（`mute`），`/chatbox/input`、`/chatbox/typing`。

从 VRChat 收（`--listen-port` 不是 0 时）：`/avatar/change`、`/avatar/parameters/MuteSelf`、`/avatar/parameters/Seated`、`/avatar/parameters/InStation`。
