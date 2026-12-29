# SPDX-License-Identifier: AGPL-3.0-only
# vrc_body.py 出毛病时的行为：假的动作服务器（这里起，18765），OSC 发到 19020（这里听）。不碰真的服务器和 VRChat。
# 用法：.venv/Scripts/python.exe tools/test_vrc_body_faults.py
import asyncio
import json
import os
import subprocess
import sys
import threading
import time

import websockets
from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BODY = os.path.join(os.path.dirname(HERE), "vrc_body.py")
WS_PORT, OSC_PORT = 18765, 19020
fails = 0


def ok(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        fails += 1


got = []
lock = threading.Lock()


def on_any(addr, *args):
    with lock:
        got.append((time.monotonic(), addr, args))


disp = Dispatcher()
disp.set_default_handler(on_any)
osc_server = ThreadingOSCUDPServer(("127.0.0.1", OSC_PORT), disp)
threading.Thread(target=osc_server.serve_forever, daemon=True).start()


def msgs(addr, since=0.0):
    with lock:
        return [(t, a) for t, ad, a in got if ad == addr and t >= since]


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
            if server["mode"] == "close":
                await ws.close()
                return
            await ws.send(json.dumps({"type": "frame", "t": 0, "params": {"RArmUp": 0.5, "_vfwd": server["vfwd"]}}))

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


def start(extra=()):
    p = subprocess.Popen([sys.executable, BODY, "--server", f"ws://127.0.0.1:{WS_PORT}", "--osc-port", str(OSC_PORT), "--listen-port", "0", *extra],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")

    def read():
        for line in p.stdout:
            try:
                events.append((time.monotonic(), json.loads(line)))
            except json.JSONDecodeError:
                pass
    threading.Thread(target=read, daemon=True).start()
    return p


def send(p, **op):
    p.stdin.write(json.dumps(op) + "\n")
    p.stdin.flush()


def wait_ev(pred, secs, since=0.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        for t, e in list(events):
            if t >= since and pred(e):
                return e
        time.sleep(0.05)
    return None


p = start(("--loco", "1"))
ok(wait_ev(lambda e: e.get("ev") == "ready", 10) is not None, "a) --listen-port 0：照样起来（不听回传端口）")
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up"), 10) is not None, "b) 连上假服务器")

# stop 在身体交还着的时候：报 free，不报「站着」
t0 = time.monotonic()
send(p, op="stop")
e = wait_ev(lambda e: e.get("ev") == "doing", 3, t0)
ok(e is not None and e.get("free") is True and not e.get("stopped"), f"c) 身体本来就是游戏的时候 stop：报交还着（{e}）")

# 走起来，Enable 每秒补一次
server["vfwd"] = 2.0
t1 = time.monotonic()
send(p, op="do", motion="walks forward")
time.sleep(2.6)
ok(len([a for _, a in msgs("/avatar/parameters/FBT/Enable", t1) if a == (True,)]) >= 3, "d) 驱动着的时候 Enable 每秒补一次")
walk = [a[0] for _, a in msgs("/input/Vertical", t1)]
ok(len(walk) > 30 and max(walk) > 0.5, f"e) 走动推着输入（最大 {max(walk) if walk else None}）")

# free 之后再做一个不走的动作：不能带着上一次的步子
send(p, op="free")
wait_ev(lambda e: e.get("ev") == "doing" and e.get("free"), 3, time.monotonic() - 0.1)
server["vfwd"] = 0.0
time.sleep(0.3)
t2 = time.monotonic()
send(p, op="do", motion="waves")
time.sleep(1.5)
after = [a[0] for _, a in msgs("/input/Vertical", t2)]
ok(len(after) > 0 and max(after) < 0.31, f"f) 交还后再做不走的动作：没有残留的步子（最大 {max(after) if after else None}）")

# 卡住：连接在、帧不来
server["vfwd"] = 2.0
time.sleep(0.5)
server["mode"] = "stall"
t3 = time.monotonic()
time.sleep(1.0)
v = [a[0] for t, a in msgs("/input/Vertical", t3) if t > t3 + 0.6]
ok(len(v) > 0 and all(x == 0.0 for x in v), f"g) 0.5 秒没新帧：走动输入归零（{len(v)} 条都是 0）")
e = wait_ev(lambda e: e.get("ev") == "doing" and e.get("reason") == "stall", 4, t3)
ok(e is not None, "h) 3 秒没新帧：身体交还，告诉桥（reason stall）")
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t3)), "i) 交还时发了 Enable=false")
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is False, 4, t3) is not None
   and wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is True, 8, t3 + 3.0) is not None,
   "i2) 卡顿后断开重连一次：连得上就重新报连着")
t4 = time.monotonic()
time.sleep(1.2)
ok(len([1 for _, a in msgs("/avatar/parameters/FBT/Enable", t4) if a == (True,)]) == 0, "j) 交还以后不再补 Enable")
# 交还那一下游戏可能正卡着没收包：之后还要再说一次
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t4)) and any(a == (0.0,) for _, a in msgs("/input/Vertical", t4)),
   "j2) 交还以后每秒补发一次 Enable=false 和走动归零")

# 服务器断开
server["mode"] = "normal"
send(p, op="do", motion="waves")
time.sleep(1.0)
t5 = time.monotonic()
server["mode"] = "close"
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is False, 4, t5) is not None, "k) 服务器断开：报动作模型断了")
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("reason") == "server", 4, t5) is not None, "l) 断开时身体交还（reason server）")
server["mode"] = "normal"
ok(wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is True, 8, t5) is not None, "m) 服务器回来：重新连上（身体不自己接着动）")

# 退出：先交还，服务器没回话也不卡
t6 = time.monotonic()
send(p, op="quit")
try:
    p.wait(5)
except subprocess.TimeoutExpired:
    p.kill()
ok(p.returncode is not None and time.monotonic() - t6 < 4, f"n) quit 很快退出（{time.monotonic() - t6:.1f} 秒）")
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t6)), "o) 退出前交还")
osc_server.shutdown()
print(f"done, {fails} failed")
sys.exit(1 if fails else 0)
