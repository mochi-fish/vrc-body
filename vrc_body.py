# SPDX-License-Identifier: AGPL-3.0-only
# AI 角色在 VRChat（桌面模式）里的身体。桥（mochi-fish/fish-sessionless 里 local-bridge 的 VRChat 一条）
# 用 stdin/stdout 的 JSON 行跟它说话，一行一条。
#
# 桥 → 身体（op）：
#   {"op":"do","motion":"a person waves","once":false,"seconds":0}   做一个动作；once 做一次，seconds 做几秒，都没有就一直做
#   {"op":"steps","steps":["...","..."],"seconds_each":4}            按顺序做
#   {"op":"stop"}      回到生成的站姿（身体还是这里在驱动）
#   {"op":"free"}      身体交还给游戏：动作服务器暂停，FBT/Enable 关掉，输入归零
#   {"op":"chatbox","id":1,"text":"…","gap":3.5}   头顶聊天框；发完等 gap 秒再发下一条
#   {"op":"typing","on":true}
#   {"op":"mute"}      确认角色的麦是静音的；不知道当前状态时不去按（按了反而可能打开）
#   {"op":"status"}    {"op":"quit"}
# 身体 → 桥（ev）：ready、server（up/down）、avatar、mute、seated、doing、chatbox_sent、status、error、bye
#
# 由本仓的 motion_cli.py 改来；motion_cli.py 又改自 ProjectGabriel-Remastered（HoppouAI）的 scripts/motion_cli.py。
# 按 AGPL-3.0 发布，2026-11 修改，见 NOTICE。单独一个进程：动作服务器只经 websocket、VRChat 只经 OSC 和它说话。
# stdin 断了（桥没了）就把身体交还、退出：不能没人管的时候还在动。

import argparse
import asyncio
import json
import math
import sys
import threading
import time
from collections import deque

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

PREFIX = "/avatar/parameters/FBT/"
SEND_HZ = 60.0
SMOOTH_TAU = 0.02
INTERP_DELAY_FRAMES = 1.5
LOCO_TAU = 0.4
WALK_FULL_MPS = 2.0
RUN_FULL_MPS = 4.0
RUN_ON_MPS = 2.0
RUN_OFF_MPS = 1.7
TURN_FULL_RADS = 1.8
AXIS_DEADZONE = 0.3
AXIS_CUTOFF = 0.15
RECONNECT_S = 3.0
CLOSE_S = 2.0         # 关连接时服务器这么久没回话（整个冻住了）就硬断
STALL_STOP_S = 0.5    # 这么久没有新帧：走动的输入归零
STALL_FREE_S = 3.0    # 再久：身体交还给游戏
STALL_FIRST_S = 10.0  # 刚开始做、还没收到第一帧时：生成第一段要时间，多等一会儿
FREE_RESEND_S = 30.0  # 交还以后这么久之内每秒补发一次：游戏卡住（切世界、读盘）时发的包会丢

PARAMS = [
    "SpineFB", "SpineLR", "SpineTW",
    "HeadNod", "HeadTilt", "HeadTurn",
    "LArmUp", "LArmFB", "LArmTW", "LElbow", "LWristUD", "LWristIO",
    "RArmUp", "RArmFB", "RArmTW", "RElbow", "RWristUD", "RWristIO",
    "LLegFB", "LLegIO", "LLegTW", "LKnee", "LFootUD",
    "RLegFB", "RLegIO", "RLegTW", "RKnee", "RFootUD",
    "HipsY", "HipsPitch", "HipsRoll",
]


def out(ev, **kw):
    sys.stdout.write(json.dumps({"ev": ev, **kw}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(msg):
    sys.stderr.write(time.strftime("%H:%M:%S ") + msg + "\n")
    sys.stderr.flush()


def snap_axis(v):
    if abs(v) < AXIS_CUTOFF:
        return 0.0
    return math.copysign(min(1.0, max(AXIS_DEADZONE, abs(v))), v)


def number(v, name):
    """桥给的数。无穷大和 NaN 不收：gap 是无穷大的话，说话的循环永远睡在那一条上，后面的都出不来，也没人知道。"""
    n = float(v)
    if not math.isfinite(n):
        raise ValueError(f"{name} 不是有限的数")
    return n


class Osc(SimpleUDPClient):
    """发不出去（网断了、系统的发送缓冲满了）只当丢了一个包：UDP 本来就会丢，身体这边该补的都有补发。
    抛出去的话发送循环、重连循环会整个停掉，看门狗就在里头：身体一直占着，没人放手。
    出的错会返回（发出去了返回 None）：聊天框的话不补发，丢了哪一句得跟桥说。"""
    complain_at = 0.0

    def send_message(self, address, value):
        try:
            super().send_message(address, value)
        except OSError as e:
            now = time.monotonic()
            if now >= self.complain_at:
                self.complain_at = now + 30.0  # 一秒两千个包，不能每个都说
                out("error", message=f"OSC 发不出去：{e}"[:200])
            return e
        return None


class Body:
    def __init__(self, args):
        self.osc = Osc(args.osc_host, args.osc_port)
        self.server_url = args.server
        self.loco = bool(args.loco)
        self.frame_hz = 20.0
        self.target = {p: 0.0 for p in PARAMS}
        self.current = {p: 0.0 for p in PARAMS}
        self.buffer = deque(maxlen=64)
        self.frame_index = 0
        self.play = None
        self.got_frame = False
        self.vfwd = self.vside = self.vyaw = 0.0
        self.last_frame_at = 0.0
        self.enabled = False  # 只有桥要动作的时候这里才驱动身体
        self.enabled_at = 0.0
        self.released_at = -math.inf  # 还没交还过
        self.ws = None
        self.mode = "free"  # free | idle | motion
        self.motion = ""
        self.once = False
        self.stop_at = None
        self.avatar = None
        self.muted = None
        self.seated = None
        self.chat_q = asyncio.Queue()
        self.quit_ev = asyncio.Event()

    # ---- 身体 ----
    def zero_inputs(self):
        for a in ("Vertical", "Horizontal", "LookHorizontal"):
            self.osc.send_message("/input/" + a, 0.0)
        self.osc.send_message("/input/Run", 0)

    def release(self):
        self.enabled = False
        self.released_at = time.monotonic()
        self.vfwd = self.vside = self.vyaw = 0.0  # 下一次动作不能带着上一次没走完的步子
        self.send_release()

    def send_release(self):
        self.osc.send_message(PREFIX + "Enable", False)
        self.zero_inputs()

    def enable(self):
        if not self.enabled:
            self.enabled = True
            self.enabled_at = time.monotonic()
            self.osc.send_message(PREFIX + "Enable", True)
            self.zero_inputs()

    def stall_release(self):
        # 动作模型几秒没给新帧：身体交还，告诉桥
        self.stop_at = None
        self.mode, self.motion = "free", ""
        self.release()
        self.buffer.clear()
        self.play = None
        self.got_frame = False
        out("doing", free=True, reason="stall")
        asyncio.create_task(self.recheck_server())

    async def recheck_server(self):
        # 不给帧却还连着的那条连接不可信：先让它停下，再断开重连一次。连得上 server_loop 会重新报 up，连不上就报 down
        await self.reset_server()
        # 先不认它再关：正在关的连接上 send 会一直等到关完，这时候来的 op（放手也是）全堵在后面
        ws, self.ws = self.ws, None
        if ws is not None:
            await ws.close()

    async def send_server(self, msg):
        if self.ws is None:
            return False
        try:
            await self.ws.send(json.dumps(msg))
            return True
        except Exception as e:  # 连接刚断，等重连
            log(f"send failed: {e}")
            return False

    def sample(self, dt):
        if not self.buffer:
            return self.target
        oldest, latest = self.buffer[0][0], self.buffer[-1][0]
        want = latest - INTERP_DELAY_FRAMES
        if self.play is None or abs(want - self.play) > 12.0:
            self.play = want
        lean = max(-0.5, min(0.5, 0.5 * (want - self.play)))
        self.play = max(float(oldest), min(float(latest), self.play + dt * self.frame_hz * (1.0 + lean)))
        i = int(math.floor(self.play)) - oldest
        a = self.buffer[i][1]
        b = self.buffer[min(i + 1, len(self.buffer) - 1)][1]
        frac = self.play - math.floor(self.play)
        return {p: a[p] + (b[p] - a[p]) * frac for p in a}

    async def sender(self):
        interval = 1.0 / SEND_HZ
        last = time.monotonic()
        last_enable = 0.0
        sv = sh = sl = 0.0
        running = False
        while not self.quit_ev.is_set():
            now = time.monotonic()
            dt = max(1e-3, now - last)
            last = now
            alpha = 1.0 - math.exp(-dt / SMOOTH_TAU)
            beta = 1.0 - math.exp(-dt / LOCO_TAU)
            if self.stop_at is not None and now >= self.stop_at:
                self.stop_at = None
                await self.do_stop()
            if self.enabled and now - last_enable >= 1.0:
                # 换形象、换世界、重置形象都会把它清掉：驱动着的时候每秒补一次
                self.osc.send_message(PREFIX + "Enable", True)
                last_enable = now
            elif not self.enabled and now - last_enable >= 1.0 and now - self.released_at < FREE_RESEND_S:
                # 只发一次的话，正好碰上游戏没在收包，她就一直往前走。不一直补：身体已经是游戏的了，别老去碰它的输入
                self.send_release()
                last_enable = now
            # 看门狗：动作模型没给新帧。0.5 秒停步（姿势留着），再久就交还（还没收到第一帧时多等一会儿：生成第一段要时间）
            stale = False
            if self.enabled:
                quiet = now - max(self.last_frame_at, self.enabled_at)
                stale = quiet > STALL_STOP_S
                if quiet > (STALL_FREE_S if self.got_frame else STALL_FIRST_S):
                    self.stall_release()
            if not (self.got_frame and self.enabled):
                sv = sh = sl = 0.0
                running = False
            if self.got_frame and self.enabled:
                pose = self.sample(dt)
                for p in PARAMS:
                    self.current[p] += (pose.get(p, self.target[p]) - self.current[p]) * alpha
                    self.osc.send_message(PREFIX + p, float(self.current[p]))
                if self.loco and stale:
                    sv = sh = sl = 0.0
                    running = False
                    self.zero_inputs()
                elif self.loco:
                    speed = math.hypot(self.vfwd, self.vside)
                    if running and speed < RUN_OFF_MPS:
                        running = False
                    elif not running and speed > RUN_ON_MPS:
                        running = True
                    full = RUN_FULL_MPS if running else WALK_FULL_MPS
                    sv += (self.vfwd / full - sv) * beta
                    sh += (self.vside / full - sh) * beta
                    sl += (self.vyaw / TURN_FULL_RADS - sl) * beta
                    self.osc.send_message("/input/Run", 1 if running else 0)
                    self.osc.send_message("/input/Vertical", float(snap_axis(sv)))
                    self.osc.send_message("/input/Horizontal", float(snap_axis(sh)))
                    self.osc.send_message("/input/LookHorizontal", float(max(-1.0, min(1.0, sl))))
            # 睡觉会睡过头一点：在摆姿势时提前 4 毫秒醒，空转着等到点，不然看着一顿一顿。
            # 没在摆姿势就不空转：她大半时间是挂着的，早一点晚一点没人看得出来，空转却一直占着一成多的核
            left = interval - (time.monotonic() - now)
            precise = self.got_frame and self.enabled
            await asyncio.sleep(max(0.0, left - 0.004 if precise else left))
            while precise and time.monotonic() - now < interval:
                await asyncio.sleep(0)

    async def server_loop(self):
        import websockets
        was_up = None
        while not self.quit_ev.is_set():
            err = "closed"
            try:
                async with websockets.connect(self.server_url, max_size=None, open_timeout=5, close_timeout=CLOSE_S) as ws:
                    hello = json.loads(await ws.recv())
                    self.frame_hz = float(hello.get("fps") or self.frame_hz)
                    self.ws = ws
                    out("server", up=True, fps=self.frame_hz, model=hello.get("model"))
                    was_up = True
                    # 连上就先暂停，要动作时再开始生成（断线时身体已经交还，不接着做原来那个）
                    await self.send_server({"type": "reset"})
                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg.get("type") != "frame" or not self.enabled:
                            continue  # 身体交还着的时候来的帧不要：不然下一次动作开头会先放一段旧的
                        params = msg.get("params") or {}
                        if not all(math.isfinite(float(params.get(p, 0.0))) for p in (*PARAMS, "_vfwd", "_vside", "_vyaw")):
                            continue  # 混进 NaN 的帧整个不要：平滑会把它一直带下去，后面的帧再好也坏着。一直是坏的，看门狗会交还
                        for p in PARAMS:
                            if p in params:
                                self.target[p] = float(params[p])
                        self.vfwd = float(params.get("_vfwd", 0.0))
                        self.vside = float(params.get("_vside", 0.0))
                        self.vyaw = float(params.get("_vyaw", 0.0))
                        if params:
                            self.frame_index += 1
                            self.buffer.append((self.frame_index, dict(self.target)))
                            if not self.got_frame:
                                self.current.update(self.target)
                                self.got_frame = True
                        self.last_frame_at = time.monotonic()
            except Exception as e:
                err = str(e)[:160] or type(e).__name__
            self.ws = None
            if was_up is not False:
                out("server", up=False, error=err)
            was_up = False
            if self.enabled:
                # 服务器没了：别让身体停在最后一帧还占着输入
                self.stop_at = None
                self.mode, self.motion = "free", ""
                self.release()
                self.buffer.clear()
                self.play = None
                self.got_frame = False
                out("doing", free=True, reason="server")
            await asyncio.sleep(RECONNECT_S)

    async def do_motion(self, motion, once=False, seconds=0.0):
        if self.ws is None:
            out("error", op="do", message="动作服务器还没连上")
            return
        self.enable()
        self.mode, self.motion, self.once = "motion", motion, bool(once)
        await self.send_server({"type": "prompt", "text": motion, "once": bool(once)})
        self.stop_at = time.monotonic() + float(seconds) if seconds and float(seconds) > 0 else None
        out("doing", motion=motion, once=bool(once), seconds=float(seconds or 0))

    async def do_steps(self, steps, seconds_each=None):
        if self.ws is None:
            out("error", op="steps", message="动作服务器还没连上")
            return
        self.enable()
        msg = {"type": "sequence", "steps": steps, "loop_last": False}
        if seconds_each:
            msg["seconds_each"] = float(seconds_each)
        self.mode, self.motion, self.once, self.stop_at = "motion", " -> ".join(steps), True, None
        await self.send_server(msg)
        out("doing", steps=steps)

    async def do_stop(self):
        self.stop_at = None
        if self.mode == "free":
            out("doing", free=True)  # 身体本来就是游戏的
            return
        self.mode, self.motion = "idle", ""
        await self.send_server({"type": "stop"})
        out("doing", stopped=True)

    async def reset_server(self):
        try:
            await asyncio.wait_for(self.send_server({"type": "reset"}), 1.0)
        except Exception:  # 发不出去也不等：身体已经交还了
            pass

    async def do_free(self):
        self.stop_at = None
        self.mode, self.motion = "free", ""
        self.release()  # 先交还（本机 UDP，马上就到），再去让服务器停
        self.buffer.clear()
        self.play = None
        self.got_frame = False
        await self.reset_server()
        out("doing", free=True)

    # ---- 聊天框和麦 ----
    async def chat_loop(self):
        while not self.quit_ev.is_set():
            item = await self.chat_q.get()
            err = self.osc.send_message("/chatbox/input", [item["text"], True, False])
            self.osc.send_message("/chatbox/typing", False)
            if err is None:
                out("chatbox_sent", id=item["id"])
            else:
                # 每一句都说，不跟着上面 30 秒一次：两句至少隔 1.5 秒，刷不了屏
                out("error", op="chatbox", id=item["id"], message=f"聊天框这一条没发出去：{err}"[:200])
            await asyncio.sleep(max(1.5, item["gap"]))

    async def ensure_mute(self):
        if self.muted is None:
            for _ in range(30):
                await asyncio.sleep(0.1)
                if self.muted is not None:
                    break
        if self.muted is False:
            # 开着：按一下。「Toggle Voice」开着时这是切换；关着时 0 就是闭麦
            self.osc.send_message("/input/Voice", 1)
            await asyncio.sleep(0.15)
            self.osc.send_message("/input/Voice", 0)
            for _ in range(30):
                await asyncio.sleep(0.1)
                if self.muted:
                    break
        out("mute", muted=self.muted)

    def status(self):
        age = time.monotonic() - self.last_frame_at if self.last_frame_at else None
        return {
            "mode": self.mode, "motion": self.motion, "once": self.once, "enabled": self.enabled,
            "server": self.ws is not None, "frame_age": None if age is None else round(age, 2),
            "avatar": self.avatar, "muted": self.muted, "seated": self.seated, "chat_queue": self.chat_q.qsize(),
        }

    # ---- VRChat 发回来的 ----
    def on_avatar(self, _addr, *args):
        aid = str(args[0]) if args else None
        if aid != self.avatar:
            self.avatar = aid
            out("avatar", id=aid)

    def on_mute(self, _addr, *args):
        v = bool(args[0]) if args else None
        if v != self.muted:
            self.muted = v
            out("mute", muted=v, reported=True)

    def on_seated(self, _addr, *args):
        v = bool(args[0]) if args else None
        if v != self.seated:
            self.seated = v
            out("seated", on=v)

    async def handle(self, line):
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out("error", message="不是 JSON")
            return
        if not isinstance(msg, dict):
            out("error", message="不是一条 op")
            return
        op = msg.get("op")
        try:
            if op == "do":
                await self.do_motion(str(msg.get("motion", "")).strip(), msg.get("once", False), number(msg.get("seconds") or 0, "seconds"))
            elif op == "steps":
                steps = [str(s).strip() for s in (msg.get("steps") or []) if str(s).strip()]
                each = msg.get("seconds_each")
                await self.do_steps(steps, number(each, "seconds_each") if each else None)
            elif op == "stop":
                await self.do_stop()
            elif op == "free":
                await self.do_free()
            elif op == "chatbox":
                # 在这里就收拾好：排队发的循环碰上发不了的一条会整个停掉，后面的话都出不来。
                # 半个表情（按 UTF-16 截断的程序会截出来）编不成 UTF-8，去掉；NUL 在 OSC 里是结尾，新的 python-osc 见了就抛
                text = str(msg.get("text", "")).encode("utf-8", "ignore").decode("utf-8").replace("\0", "")
                self.chat_q.put_nowait({"id": msg.get("id"), "text": text, "gap": number(msg.get("gap") or 1.5, "gap")})
            elif op == "typing":
                self.osc.send_message("/chatbox/typing", bool(msg.get("on")))
            elif op == "mute":
                asyncio.create_task(self.ensure_mute())
            elif op == "status":
                out("status", **self.status())
            elif op == "quit":
                self.quit_ev.set()
            else:
                out("error", message=f"unknown op {op!r}")
        except Exception as e:
            which = {"id": msg.get("id")} if op == "chatbox" else {}  # 哪一句没说成，桥要对得上
            out("error", op=op, **which, message=str(e)[:200])


if sys.platform == "win32":
    # Windows 默认定时器 15.6ms 一跳，60hz 发送会掉到 35hz 左右
    import atexit
    import ctypes
    ctypes.windll.winmm.timeBeginPeriod(1)
    atexit.register(ctypes.windll.winmm.timeEndPeriod, 1)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="ws://127.0.0.1:8765")
    ap.add_argument("--osc-host", default="127.0.0.1")
    ap.add_argument("--osc-port", type=int, required=True, help="VRChat 收 OSC 的端口（启动参数 --osc 的第一个数，默认 9000）")
    ap.add_argument("--listen-port", type=int, required=True, help="VRChat 发回来的端口（--osc 的最后一个数，默认 9001）；0 不听")
    ap.add_argument("--loco", type=int, default=0, help="1：动作里的走动真的推着角色在世界里走")
    ap.add_argument("--allow-9000", action="store_true", help="目标就是默认端口 9000 上那台 VRChat（用户自己的号、桌面模式）时才给")
    args = ap.parse_args()
    if args.osc_port == 9000 and not args.allow_9000:
        # 9000 是 VRChat 默认收 OSC 的端口。不明确给 --allow-9000 就不发：测试或配错时不会动到正开着的那台
        out("error", message="osc-port 9000 refused")
        return

    body = Body(args)
    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()

    def reader():
        # 这个线程一停，「放手」和「桥没了」就都收不到，身体会一直占着。所以坏字节换掉接着读，真读不下去了也要说一声没了
        try:
            sys.stdin.reconfigure(errors="replace")
            for raw in sys.stdin:
                loop.call_soon_threadsafe(lines.put_nowait, raw.strip())
        finally:
            loop.call_soon_threadsafe(lines.put_nowait, None)

    threading.Thread(target=reader, daemon=True).start()

    disp = Dispatcher()
    disp.map("/avatar/change", body.on_avatar)
    disp.map("/avatar/parameters/MuteSelf", body.on_mute)
    disp.map("/avatar/parameters/Seated", body.on_seated)
    disp.map("/avatar/parameters/InStation", body.on_seated)
    disp.set_default_handler(lambda *_: None)
    transport = None
    if args.listen_port > 0:
        try:
            transport, _ = await AsyncIOOSCUDPServer(("127.0.0.1", args.listen_port), disp, loop).create_serve_endpoint()
        except OSError as e:
            # 端口被别的 OSC 工具占着：照样能动、能发聊天框，只是收不到形象、麦、坐下这些
            out("error", message=f"listen port {args.listen_port} busy: {e}"[:200])

    body.release()  # 一开始身体是游戏自己的
    tasks = [asyncio.create_task(body.sender()), asyncio.create_task(body.server_loop()), asyncio.create_task(body.chat_loop())]
    out("ready", osc_port=args.osc_port, listen_port=args.listen_port, loco=bool(args.loco))
    try:
        while not body.quit_ev.is_set():
            getter = asyncio.create_task(lines.get())
            stopper = asyncio.create_task(body.quit_ev.wait())
            done, _ = await asyncio.wait([getter, stopper, *tasks], return_when=asyncio.FIRST_COMPLETED)
            stopper.cancel()
            for t in done.intersection(tasks):
                # 这几个循环停了就是出了没料到的错。从这里抛出去：下面照样交还，进程退出，桥会重起一个。
                # 不管它的话看门狗就悄悄没了，身体一直占着
                t.result()
            if getter not in done:
                getter.cancel()
                break
            line = getter.result()
            if line is None:
                break  # 桥没了
            if line:
                await body.handle(line)
    finally:
        body.release()  # 先交还，再去让服务器停（最多等 1 秒）
        body.osc.send_message("/chatbox/typing", False)
        await body.reset_server()
        for t in tasks:
            t.cancel()
        if transport is not None:
            transport.close()
        out("bye")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
