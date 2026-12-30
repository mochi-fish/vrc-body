# 跑分

一条命令，看 vrc-body 动得顺不顺、反应快不快、出事放手准不准、动作像不像。改完代码跑一遍，跟基线比，就知道有没有变差。

```bash
python -m pip install -r requirements.txt numpy    # 身体进程要的两个包，再加 numpy
python bench/run.py                                # 平时用，一两分钟
```

| 参数 | 做什么 |
|---|---|
| `--smoke` | 最小的量，半分钟以内。只看每一项都跑得起来、质量过得了及格线，快慢没有参考价值 |
| `--full` | 量大得多，十分钟左右 |
| `--only <前缀>` | 只跑 id 以它开头的，如 `--only watchdog`、`--only calib.` |
| `--json <文件>` | 结果写成 JSON（格式 `mochi-bench/1`） |
| `--compare <基线.json>` | 跟以前的结果比 |
| `--write-baseline` | 写成 `bench/baseline.json`。要在没别的活的机器上跑 |
| `--strict-speed` | 速度变慢也算失败 |

**怎么比**：`python bench/run.py --compare bench/baseline.json`。按 id 和括号里的参数对。基线要用同一档跑出来的（都不带 `--smoke`、`--full`），不同档的量不一样，多半对不上，比的时候会提醒。

- 质量（准不准）：比基线差一点就报，没到及格线也报，退出码 1。这些数每次跑都一样，变了就是代码改出来的。及格线写着 ≤ 的，是不能超过它。
- 速度（快不快）：中位数和最快的一次都慢了三成以上，并且超过这一项自己的噪声线，才标「变慢」。只有中位数慢，多半是机器在忙别的（最快的一次本来就比噪声线还小时，只看中位数）。变慢不影响退出码，除非给 `--strict-speed`。CPU、系统、Python 版本和基线不一样时只列出来，不判。
- 退出码 2 是参数不对，或者有哪一组没跑成（最后会列出来，上面有报错）。

## 安全

绝不碰真的 VRChat：OSC 只发到跑分自己开的随机空闲端口，拿到 9000 或 9001 就直接停（`live.py` 的 `safe_port`），也从不传放行 9000 的那个参数。不连外网。主目录指到临时目录，跑完删掉。动作、avatar、标定表全是公式算的，没有任何真人或真 avatar 的数据。

## 每一项是什么意思

**真起一个 `vrc_body.py`，对面是假的动作服务器和假的 VRChat**（`cases_body.py`）。假服务器生成动作不花时间，所以量到的都是我们自己的：

| id | 变差了会看到什么 |
|---|---|
| `body.send_rate`、`body.tick_jitter`、`body.late_ticks` | 动作发涩、一顿一顿。目标是每秒 60 次、每次间隔一样 |
| `body.frame_to_osc` | 身上的姿势比服务器慢半拍。里面有一段是故意的：1.5 帧的缓冲和 20 毫秒的平滑，用来换顺滑 |
| `body.cpu_moving`、`body.cpu_free` | 和游戏抢 CPU。后一个是什么都没做、只是挂着的时候 |
| `op.do_to_move`、`op.free_to_release` | 叫她动、叫她放手，要等多久 |
| `chatbox.first_word` | 话说出口，头顶的字出来得慢 |
| `watchdog.stall_stop`、`watchdog.stall_release` | 动作服务器卡住了，她还在往前走、还占着身体。定的是 0.5 秒停步、3 秒放手 |
| `watchdog.server_gone`、`watchdog.bridge_gone` | 服务器或桥没了，她还占着身体。应该马上放手 |
| `watchdog.handback` | 上面几种事出完，身体到底交还干净没有 |
| `watchdog.game_hitch` | 游戏卡住一秒不收包（切世界、读盘），正好这时放手。那一下的包会被挤掉，所以放手以后 30 秒里每秒补发一次；不补的话是 0%，她会一直往前走。真的 VRChat 卡住时收不收包没有验证过 |

**在假时钟里跑同一份 `vrc_body.py`**（`cases_clock.py`、`vclock.py`）。时间是拨出来的，几十秒的剧本一眨眼跑完，每次结果一模一样：

| id | 变差了会看到什么 |
|---|---|
| `motion.error`、`motion.amplitude`、`motion.shake` | 平滑滤波把动作改走样了、改没劲了、改抖了。`arrival=uneven` 是帧来得忽快忽慢、偶尔卡一下的时候。算法和 `tools/filter_sim.mjs` 一样，那个脚本是拿录好的帧比几种候选滤波用的，这里量真正在用的那一种 |
| `loco.distance` | `--loco 1` 时脚底打滑：走的路、横着走的路（`sidestep`）、转的角度（`turn`）和动作对不上。挪步（`shuffle`）那一档天生不准，因为输入小于 0.3 时 VRChat 不动，只能抬到 0.3 |
| `body.idle_turns` | 她只是挂着，进程却在空转，和游戏抢 CPU。没在摆姿势时事件循环一拍转两圈就够，每秒 120 圈上下。真占了多少 CPU 看 `body.cpu_free`，那个随机器变，这个每次一样 |
| `watchdog.rules` | 看门狗该停不停，或者只是卡了一下就把身体放了。0.5 秒、3 秒、10 秒是照 [`docs/protocol.md`](../docs/protocol.md) 写死的：真要改这几个数，代码、文档和这里一起改 |
| `chatbox.pacing` | 话漏了、乱了、发太快被 VRChat 吞了 |
| `mute.rules` | 本来闭着的麦被按开了，或者没闭上却说闭上了 |

**标定表反解**（`cases_calib.py`，跑 `server/arm_calib.py`）。`synth.py` 里有一具公式算的 avatar，头大肩窄手短，按 Unity 量表的格数量出一张和真的一样大的表；解出来的参数再用公式摆回去，和原动作比：

| id | 变差了会看到什么 |
|---|---|
| `calib.frame` | 动作服务器每帧多花的时间。太久帧就跟不上 |
| `calib.direction` | 手臂、腿、脚、胸口和头朝的方向和原动作不一样 |
| `calib.lean_back` | 坐着往后仰时上身翻过去，看着像倒立 |
| `calib.foot_height` | 脚悬空或者陷进地里 |
| `calib.clap_gap`、`calib.touch_head`、`calib.in_head` | 拍手拍不到一起，摸头摸不到、或者手插进头里 |
| `calib.jumps` | 某个关节突然跳一下 |
| `calib.solver` | 手臂反解这一步的误差，用 `tools/solver_residual.py` 的算法。`table=9` 是仓里的示例表 |

**Kimodo 引擎的排队**（`cases_engine.py`，跑 `server/kimodo_engine.py`）。torch 和 Kimodo 换成一个只会睡觉的假模型，生成一秒动作睡多久写在 `model_s_per_s` 里：

| id | 变差了会看到什么 |
|---|---|
| `engine.extra_wait` | 换动作时，除了模型生成，引擎自己又多等的时间。叫她做个动作，从开口到动起来大约是 `op.do_to_move` + 模型读提示和生成 + 这个 |
| `engine.frozen` | 下一段还没生成好，她定在半空 |

## 量不到的

- 真的 VRChat 怎么插值、网络同步给别人以后什么样。
- 真模型生成要多久、动作好不好看（要 GPU）；ARDY 引擎；文本编码器。
- 上游 `motion_server` 自己的部分：`retarget_core.py` 的时间和误差、发帧循环、几个 `patch_*.py` 打得上打不上。上游代码不在本仓。装好以后可以用 `tools/time_retarget.py`、`tools/solver_residual.py` 拿录好的动作量。
- 真 avatar 准不准。合成的那具只能看出代码有没有变差，它的度数和厘米数不代表你的 avatar。真的要量表以后用 `tools/ab-round.sh` 渲染出来比。
- 防止腿翻面、手腕抖的两个参数（`RETARGET_LEG_CONTINUITY`、`WRIST_MAX_STEP`）：合成的动作里用不上，关掉这里也看不出来。
- Windows。身体平时跑在 Windows 上，那边的计时器和 Linux 不一样，`body.*` 要在那台机器上跑才算数。读进程 CPU 的 Windows 写法还没在 Windows 上试过；macOS 上没有 `body.cpu_*` 这两项。

加一项：在对应的 `cases_*.py` 里用 `@group('<id>')` 登记，返回 `speed(...)` 或 `quality(...)`。先问一句「它变差了用户会看到什么」，答不上来就别加。`tools/test_bench.py` 会在 CI 里把每一项都用最小的量跑一遍，只卡质量，不卡快慢。
