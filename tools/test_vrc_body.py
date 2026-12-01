# SPDX-License-Identifier: AGPL-3.0-only
# vrc_body.py 的测试：真的本机动作服务器（ws://127.0.0.1:8765），OSC 发到 19010（这里听），VRChat 的回传假装从 19011 进去。
# 不碰 VRChat、不用 9000/9001。用法：.venv/Scripts/python.exe tools/test_vrc_body.py
import json
import os
import subprocess
import sys
import threading
import time

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

HERE = os.path.dirname(os.path.abspath(__file__))
BODY = os.path.join(os.path.dirname(HERE), "vrc_body.py")
OUT_PORT, IN_PORT = 19010, 19011
fails = 0


def ok(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        fails += 1


got = []  # (t, address, args)
lock = threading.Lock()


def on_any(addr, *args):
    with lock:
        got.append((time.monotonic(), addr, args))


disp = Dispatcher()
disp.set_default_handler(on_any)
osc_server = ThreadingOSCUDPServer(("127.0.0.1", OUT_PORT), disp)
threading.Thread(target=osc_server.serve_forever, daemon=True).start()
vrchat = SimpleUDPClient("127.0.0.1", IN_PORT)

events = []


def start(extra=()):
    p = subprocess.Popen([sys.executable, BODY, "--osc-port", str(OUT_PORT), "--listen-port", str(IN_PORT), *extra],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")

    def read():
        for line in p.stdout:
            try:
                events.append((time.monotonic(), json.loads(line)))
            except json.JSONDecodeError:
                events.append((time.monotonic(), {"ev": "garbage", "line": line}))
    threading.Thread(target=read, daemon=True).start()
    return p


def send(p, **op):
    p.stdin.write(json.dumps(op, ensure_ascii=False) + "\n")
    p.stdin.flush()


def wait_ev(pred, secs):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        for _, e in list(events):
            if pred(e):
                return e
        time.sleep(0.05)
    return None


def msgs(addr, since=0.0):
    with lock:
        return [(t, a) for t, ad, a in got if ad == addr and t >= since]


# 9000 拒绝
p0 = subprocess.run([sys.executable, BODY, "--osc-port", "9000", "--listen-port", str(IN_PORT)], input="", capture_output=True, text=True, encoding="utf-8", timeout=30)
ok("9000 refused" in p0.stdout, "a) osc-port 9000（另一台客户端的端口）直接拒绝")

p = start()
ok(wait_ev(lambda e: e.get("ev") == "ready", 10) is not None, "b) 起来报 ready")
time.sleep(0.3)
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable")), "c) 一开始身体是游戏自己的（FBT/Enable false）")
up = wait_ev(lambda e: e.get("ev") == "server" and e.get("up") is True, 15)
ok(up is not None and up.get("fps") == 30, f"d) 连上本机动作服务器（{up}）")
t_before = time.monotonic()
time.sleep(1.0)
ok(len(msgs(PREFIX := "/avatar/parameters/FBT/SpineFB", t_before)) == 0, "e) 没要动作时不发骨骼参数（服务器暂停着）")

t_do = time.monotonic()
send(p, op="do", motion="a person waves with the right hand")
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("motion") == "a person waves with the right hand", 5) is not None, "f) do 回报在做")
time.sleep(4.0)
spine = msgs("/avatar/parameters/FBT/RArmUp", t_do)
ok(any(a == (True,) for _, a in msgs("/avatar/parameters/FBT/Enable", t_do)), "g) 要动作时打开 FBT/Enable")
rate = len(spine) / 4.0
ok(rate > 30, f"h) 骨骼参数在发（RArmUp 每秒 {rate:.0f} 条）")

send(p, op="status")
st = wait_ev(lambda e: e.get("ev") == "status", 3)
ok(st is not None and st.get("mode") == "motion" and st.get("server") is True, f"i) status 说得清在做什么（{st}）")

# 聊天框：两条之间隔 gap
t_chat = time.monotonic()
send(p, op="chatbox", id=1, text="你好，这是第一条", gap=2.0)
send(p, op="chatbox", id=2, text="第二条", gap=1.5)
wait_ev(lambda e: e.get("ev") == "chatbox_sent" and e.get("id") == 2, 6)
cb = msgs("/chatbox/input", t_chat)
ok(len(cb) == 2 and cb[0][1] == ("你好，这是第一条", True, False), f"j) 聊天框发的是 [文字, true, false]，中文原样（{cb[:1]}）")
ok(len(cb) == 2 and cb[1][0] - cb[0][0] >= 1.9, f"k) 两条之间按 gap 隔开（{(cb[1][0] - cb[0][0]) if len(cb) == 2 else '?'} 秒）")

# VRChat 回传
vrchat.send_message("/avatar/change", "avtr_test_123")
vrchat.send_message("/avatar/parameters/MuteSelf", False)
ok(wait_ev(lambda e: e.get("ev") == "avatar" and e.get("id") == "avtr_test_123", 3) is not None, "l) 换形象报上来")
ok(wait_ev(lambda e: e.get("ev") == "mute" and e.get("muted") is False, 3) is not None, "m) 麦开着报上来")
t_mute = time.monotonic()
send(p, op="mute")
time.sleep(0.5)
voice = [a for _, a in msgs("/input/Voice", t_mute)]
ok(voice[:2] == [(1,), (0,)], f"n) 麦开着时按一下 Voice（1 再 0）：{voice}")
vrchat.send_message("/avatar/parameters/MuteSelf", True)
ok(wait_ev(lambda e: e.get("ev") == "mute" and e.get("muted") is True and "reported" not in e, 5) is not None, "o) 按完等到 VRChat 报静音，才说静音了")
t_mute2 = time.monotonic()
send(p, op="mute")
time.sleep(0.6)
ok(len(msgs("/input/Voice", t_mute2)) == 0, "p) 已经静音就不再按（按了会打开）")

# seconds：到点自己回站姿
send(p, op="do", motion="a person claps", seconds=1.5)
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("stopped") is True, 5) is not None, "q) seconds 到了自己回到站着")

# free：交还身体
t_free = time.monotonic()
send(p, op="free")
ok(wait_ev(lambda e: e.get("ev") == "doing" and e.get("free") is True, 3) is not None, "r) free 回报交还了")
time.sleep(0.5)
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t_free)) and any(a == (0.0,) for _, a in msgs("/input/Vertical", t_free)), "s) free 关掉 FBT/Enable、输入归零")
t_after = time.monotonic()
time.sleep(1.0)
ok(len(msgs("/avatar/parameters/FBT/RArmUp", t_after)) == 0, "t) 交还以后不再发骨骼参数")

# 桥没了（stdin 断）：交还身体、退出
send(p, op="do", motion="a person waves")
time.sleep(1.0)
t_close = time.monotonic()
p.stdin.close()
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
ok(p.returncode is not None, "u) stdin 断了就退出")
ok(any(a == (False,) for _, a in msgs("/avatar/parameters/FBT/Enable", t_close)) and any(e.get("ev") == "bye" for _, e in events), "v) 退出前交还身体")
ok(not any(e.get("ev") == "garbage" for _, e in events), "w) stdout 只有 JSON 行")
osc_server.shutdown()
print(f"done, {fails} failed")
sys.exit(1 if fails else 0)
