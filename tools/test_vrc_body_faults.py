# SPDX-License-Identifier: AGPL-3.0-only
# vrc_body.py 出毛病时的行为：假的动作服务器（这里起，18765），OSC 发到 19020（这里听）。不碰真的服务器和 VRChat。
# 用法：.venv/Scripts/python.exe tools/test_vrc_body_faults.py
import asyncio
import json
import math
import os
import subprocess
import sys
import threading
import time

import websockets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = os.path.join(ROOT, "vrc_body.py")
sys.path[:0] = [os.path.join(ROOT, "bench"), ROOT]
from live import OscSink  # noqa: E402

WS_PORT, OSC_PORT = 18765, 19020
fails = 0


def ok(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        fails += 1


sink = OscSink(4 << 20, OSC_PORT)
msgs = sink.args


# 假服务器：mode 决定收到 prompt 以后怎么发帧
server = {"mode": "normal", "vfwd": 0.0, "conn": None, "prompts": []}


async def handler(ws):
    server["conn"] = ws
    await ws.send(json.dumps({"type": "hello", "backend": "ardy", "model": "fake", "fps": 30}))
    sending = False

    async def frames():
        while True:
            await asyncio.sleep(1 / 30)
            if not sending:
                continue
            if server["mode"] == "stall":
                continue  # 连接还在，帧不来了
            if server["mode"] == "freeze":
                server["mode"] = "normal"
                time.sleep(10)  # 整个服务器冻住：连着，什么都不回，关连接也不理
            if server["mode"] == "close":
                await ws.close()
                return
            bad = server["mode"] == "nan"
            await ws.send(json.dumps({"type": "frame", "t": 0, "params": {"RArmUp": math.nan if bad else 0.5, "_vfwd": math.nan if bad else server["vfwd"]}}))

    task = asyncio.create_task(frames())
    try:
        async for raw in ws:
            m = json.loads(raw)
            server["prompts"].append(m)
            if m.get("type") in ("prompt", "sequence", "stop"):
                sending = True
            elif m.get("type") == "reset":
                sending = False
    except Exception:
        pass
    finally:
        task.cancel()


def run_server():
    async def main():
        async with websockets.serve(handler, "127.0.0.1", WS_PORT):
            await asyncio.Future()
    asyncio.run(main())


threading.Thread(target=run_server, daemon=True).start()
time.sleep(0.5)

events = []


def start(extra=(), sabotage=None):
    # sabotage：起来之前先在 vrc_body 里动点手脚的代码，用来弄出平时等不来的错
    run = [BODY] if sabotage is None else ["-B", "-c", f"import asyncio, sys\nsys.path.insert(0, {ROOT!r})\nimport vrc_body\n{sabotage}\nasyncio.run(vrc_body.main())"]
    p = subprocess.Popen([sys.executable, *run, "--server", f"ws://127.0.0.1:{WS_PORT}", "--osc-port", str(OSC_PORT), "--listen-port", "0", *extra],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})  # 桥也是这样起的

    def read():
        for line in p.stdout:
            try:
                events.append((time.perf_counter(), json.loads(line)))
            except json.JSONDecodeError:
                pass
    threading.Thread(target=read, daemon=True).start()
    return p


def send(p, **op):
    p.stdin.write(json.dumps(op) + "\n")
    p.stdin.flush()


def wait_ev(pred, secs, since=0.0):
    end = time.perf_counter() + secs
    while time.perf_counter() < end:
        for t, e in list(events):
            if t >= since and pred(e):
                return e
        time.sleep(0.05)
    return None


p = start(("--loco", "1"))
ok(wait_ev(lambda e: e.get("ev") == "ready", 10) is not None, "a) --listen-port 0：照样起来（不听回传端口）")
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up"), 10) is not None, "b) 连上假服务器")

# stop 在身体交还着的时候：报 free，不报「站着」
t0 = time.perf_counter()
send(p, op="stop")
e = wait_ev(lambda e: e.get("ev") == "doing", 3, t0)
ok(e is not None and e.get("free") is True and not e.get("stopped"), f"c) 身体本来就是游戏的时候 stop：报交还着（{e}）")

# 走起来，Enable 每秒补一次
server["vfwd"] = 2.0
t1 = time.perf_counter()
send(p, op="do", motion="walks forward")
time.sleep(2.6)
ok(len([a for _, a in msgs("/avatar/parameters/FBT/Enable", t1) if a == (True,)]) >= 3, "d) 驱动着的时候 Enable 每秒补一次")
walk = [a[0] for _, a in msgs("/input/Vertical", t1)]
ok(len(walk) > 30 and max(walk) > 0.5, f"e) 走动推着输入（最大 {max(walk) if walk else None}）")

# free 之后再做一个不走的动作：不能带着上一次的步子
send(p, op="free")
wait_ev(lambda e: e.get("ev") == "doing" and e.get("free"), 3, time.perf_counter() - 0.1)
server["vfwd"] = 0.0
time.sleep(0.3)
t2 = time.perf_counter()
send(p, op="do", motion="waves")
time.sleep(1.5)
after = [a[0] for _, a in msgs("/input/Vertical", t2)]
ok(len(after) > 0 and max(after) < 0.31, f"f) 交还后再做不走的动作：没有残留的步子（最大 {max(after) if after else None}）")

# 混进几帧 NaN：不要它们，后面的帧照常
t2 = time.perf_counter()
server["mode"] = "nan"
time.sleep(0.3)
server["mode"] = "normal"
time.sleep(0.5)
sent = [a[0] for name in ("/avatar/parameters/FBT/RArmUp", "/input/Vertical") for _, a in msgs(name, t2)]
ok(len(sent) > 30 and all(math.isfinite(x) for x in sent) and abs(sent[-1]) < 0.31, f"f2) 几帧里混进 NaN：发出去的都是数（{sum(not math.isfinite(x) for x in sent)} / {len(sent)} 条不是）")

# 卡住：连接在、帧不来
server["vfwd"] = 2.0
time.sleep(0.5)
server["mode"] = "stall"
t3 = time.perf_counter()
time.sleep(1.0)
v = [a[0] for t, a in msgs("/input/Vertical", t3) if t > t3 + 0.6]
ok(len(v) > 0 and all(x == 0.0 for x in v), f"g) 0.5 秒没新帧：走动输入归零（{len(v)} 条都是 0）")
e = wait_ev(lambda e: e.get("ev") == "doing" and e.get("reason") == "stall", 4, t3)
ok(e is not None, "h) 3 秒没新帧：身体交还，告诉桥（reason stall）")
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t3)), "i) 交还时发了 Enable=false")
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is False, 4, t3) is not None
   and wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is True, 8, t3 + 3.0) is not None,
   "i2) 卡顿后断开重连一次：连得上就重新报连着")
t4 = time.perf_counter()
time.sleep(1.2)
ok(len([1 for _, a in msgs("/avatar/parameters/FBT/Enable", t4) if a == (True,)]) == 0, "j) 交还以后不再补 Enable")
# 交还那一下游戏可能正卡着没收包：之后还要再说一次
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t4)) and any(a == (0.0,) for _, a in msgs("/input/Vertical", t4)),
   "j2) 交还以后每秒补发一次 Enable=false 和走动归零")

# 服务器断开
server["mode"] = "normal"
send(p, op="do", motion="waves")
time.sleep(1.0)
t5 = time.perf_counter()
server["mode"] = "close"
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is False, 4, t5) is not None, "k) 服务器断开：报动作模型断了")
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("reason") == "server", 4, t5) is not None, "l) 断开时身体交还（reason server）")
server["mode"] = "normal"
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is True, 8, t5) is not None, "m) 服务器回来：重新连上（身体不自己接着动）")

# 退出：先交还，服务器没回话也不卡
t6 = time.perf_counter()
send(p, op="quit")
try:
    p.wait(5)
except subprocess.TimeoutExpired:
    p.kill()
ok(p.returncode is not None and time.perf_counter() - t6 < 4, f"n) quit 很快退出（{time.perf_counter() - t6:.1f} 秒）")
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t6)), "o) 退出前交还")

# OSC 有一阵发不出去（网断了）：只当丢了包，通了接着动，看门狗也还在
seen = len(events)
t7 = time.perf_counter()
p = start(("--loco", "1"), """
from pythonosc.udp_client import UDPClient
real, n = UDPClient.send, 0
def send(self, content):
    global n
    n += 1
    if 1000 <= n < 3000:  # 动起来以后一秒两千个包，断大约一秒
        raise OSError(101, "Network is unreachable")
    real(self, content)
UDPClient.send = send
""")
wait_ev(lambda e: e.get("ev") == "server" and e.get("up"), 10, t7)
send(p, op="do", motion="walks forward")
told = wait_ev(lambda e: e.get("ev") == "error" and "OSC" in e.get("message", ""), 8, t7)
time.sleep(2.0)
t8 = time.perf_counter()
time.sleep(0.5)
ok(told is not None and len([1 for t, e in events[seen:] if e.get("ev") == "error"]) == 1, f"p) OSC 发不出去：告诉桥，只说一次（{told}）")
ok(len(msgs("/avatar/parameters/FBT/RArmUp", t8)) > 10, "q) 通了以后接着动")
server["mode"] = "stall"
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("reason") == "stall", 6, t8) is not None and any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t8)),
   "r) 看门狗还在：没新帧照样交还")
server["mode"] = "normal"
send(p, op="quit")
p.wait(10)

# 发送循环碰上没料到的错：不能悄悄停了还占着身体。交还、退出，桥会重起一个
t9 = time.perf_counter()
p = start(("--loco", "1"), "vrc_body.Body.sample = None")
wait_ev(lambda e: e.get("ev") == "server" and e.get("up"), 10, t9)
send(p, op="do", motion="walks forward")
try:
    p.wait(5)
except subprocess.TimeoutExpired:
    pass
enable = [a for _, a in msgs("/avatar/parameters/FBT/Enable", t9)]
ok(p.poll() not in (None, 0) and (True,) in enable and enable[-1] == (False,), f"s) 发送循环自己出了错：身体交还，进程退出（退出码 {p.poll()}）")
p.kill()

# 桥那边来了看不懂的东西：说一声，接着听。听不见「放手」和「桥没了」，身体就一直占着
t10 = time.perf_counter()
p = start(("--loco", "1"))
wait_ev(lambda e: e.get("ev") == "server" and e.get("up"), 10, t10)
p.stdin.write("5\n")
p.stdin.flush()
p.stdin.buffer.write(b'{"op": "typing", "x": "\xff"}\n')
p.stdin.buffer.flush()
send(p, op="do", motion="walks forward")
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("motion"), 3, t10) is not None, "t) 一行不是 op、一行有坏字节：后面的 op 照样听")
# 半个表情（JS 按 UTF-16 截断会截出来）、不是数的 gap：这一条自己出问题，后面的话照样说
p.stdin.write('{"op": "chatbox", "id": 1, "text": "半个\\ud83d"}\n')
send(p, op="chatbox", id=2, text="gap 不对", gap="一会儿")
send(p, op="chatbox", id=3, text="后一句")
wait_ev(lambda e: e.get("ev") == "chatbox_sent" and e.get("id") == 3, 5, t10)
said = [a[0] for _, a in msgs("/chatbox/input", t10)]
ok(said == ["半个", "后一句"] and wait_ev(lambda e: e.get("ev") == "error" and e.get("op") == "chatbox", 1, t10) is not None, f"t2) 聊天框有一条发不了：后面的照样发（{said}）")
# 太长的一条系统不肯发（和网断了一样是 OSError）：哪一条没发出去要说清楚，不能照样报发出去了。连着两条，第二条也要说
for i, text in ((4, "长" * 30000), (5, "长" * 30000), (6, "再后一句")):
    send(p, op="chatbox", id=i, text=text)
wait_ev(lambda e: e.get("ev") == "chatbox_sent" and e.get("id") == 6, 8, t10)
said = [a[0] for _, a in msgs("/chatbox/input", t10)]
told = sorted((e["id"], e["ev"]) for t, e in list(events) if t >= t10 and "id" in e)
ok(said == ["半个", "后一句", "再后一句"] and told == [(1, "chatbox_sent"), (2, "error"), (3, "chatbox_sent"), (4, "error"), (5, "error"), (6, "chatbox_sent")],
   f"t3) 聊天框没发出去的那几条报 error、带 id，不报 chatbox_sent（{told}）")
# 无穷大的 gap（JSON 里写 1e999 就是）：当场说这一条不行，不能让后面的话都等它；字里夹着 NUL 的照样说
p.stdin.write('{"op": "chatbox", "id": 7, "text": "等不完", "gap": 1e999}\n')
p.stdin.write('{"op": "do", "motion": "walks forward", "seconds": Infinity}\n')
send(p, op="chatbox", id=8, text="夹着\0空字符")
send(p, op="chatbox", id=9, text="最后一句")
wait_ev(lambda e: e.get("ev") == "chatbox_sent" and e.get("id") == 9, 8, t10)
said = [a[0] for _, a in msgs("/chatbox/input", t10)][3:]
told = [(e.get("op"), e.get("id")) for t, e in list(events) if t >= t10 and e.get("ev") == "error" and "有限" in e.get("message", "")]
ok(said == ["夹着空字符", "最后一句"] and told == [("chatbox", 7), ("do", None)], f"t4) 无穷大的 gap、seconds 不收，后面的话照样说（{said}，{told}）")
t11 = time.perf_counter()
p.stdin.close()
try:
    p.wait(5)
except subprocess.TimeoutExpired:
    pass
ok(p.poll() == 0 and any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t11)), "u) 然后桥没了：照样交还、退出")
p.kill()

# 服务器整个冻住：看门狗放手以后连接正在关，这时候来的 op 不能堵在里头，不然又占上身体、放手要等十来秒
t12 = time.perf_counter()
p = start(("--loco", "1"))
wait_ev(lambda e: e.get("ev") == "server" and e.get("up"), 10, t12)
send(p, op="do", motion="walks forward")
time.sleep(1.0)
server["mode"] = "freeze"
wait_ev(lambda e: e.get("ev") == "doing" and e.get("reason") == "stall", 6, t12)
time.sleep(2.5)
t13 = time.perf_counter()
send(p, op="do", motion="waves")
send(p, op="free")
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("free"), 2, t13) is not None, "v) 服务器冻住时叫放手：马上就放")
ok(not any(a == (True,) for _, a in msgs("/avatar/parameters/FBT/Enable", t13)), "w) 冻住的服务器不算连着：叫动也不占身体")
p.kill()
sink.close()
print(f"done, {fails} failed")
sys.exit(1 if fails else 0)
