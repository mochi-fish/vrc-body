# SPDX-License-Identifier: AGPL-3.0-only
# 真起一个 vrc_body.py 进程要用的三样东西：假动作服务器、OSC 接收端、进程本身。时间戳都在跑分进程里用同一个时钟打。
# 量的时候主线程只睡觉，收到的包先原样存着，量完再拆：拆包占着解释器锁，会把接收线程的时间戳顶晚。
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time

import websockets
from pythonosc.osc_message import OscMessage

import vrc_body  # Windows 上 import 它会把系统计时器调到 1 毫秒，假服务器的发帧节奏也靠这个

BODY = os.path.abspath(vrc_body.__file__)
POSE = vrc_body.PREFIX + vrc_body.PARAMS[0]  # 每一拍最先发的参数，拿它当「这一拍」的时间
ENABLE = vrc_body.PREFIX + 'Enable'
WALK = '/input/Vertical'
sys.setswitchinterval(0.0005)


def safe_port(port):
    # 9000、9001 是真 VRChat 的端口。系统随机给到它们的机会几乎没有，真给到了宁可不跑
    if port in (9000, 9001):
        raise RuntimeError(f'端口 {port} 是 VRChat 的，跑分不用')
    return port


class OscSink:
    """收身体发出来的 OSC。awake 清掉时不收包，装作游戏卡住了；buffer 是系统替它攒着的字节数。"""
    def __init__(self, buffer):
        self.awake = threading.Event()
        self.awake.set()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
        self.sock.bind(('127.0.0.1', 0))
        self.port = safe_port(self.sock.getsockname()[1])
        self.raw = []
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            self.awake.wait()
            try:
                data = self.sock.recv(65535)
            except OSError:
                return  # close() 了
            if not data:
                return
            self.raw.append((time.perf_counter(), data))

    def messages(self):
        """[(时间, 地址, 第一个参数)]，按收到的先后。"""
        out = []
        for t, data in list(self.raw):
            m = OscMessage(data)
            out.append((t, m.address, m.params[0] if m.params else None))
        return out

    def close(self):
        # 光 close 叫不醒 Linux 上正堵着的 recv：先给自己发一个空包
        self.sock.sendto(b'', ('127.0.0.1', self.port))
        time.sleep(0.01)
        self.sock.close()


class MotionServer:
    """假动作服务器：收到 prompt 马上开始按 fps 发帧（生成不花时间），收到 reset 停。params(i) 给第 i 帧的参数。"""
    def __init__(self, fps, params):
        self.fps, self.params = fps, params
        self.sent = []  # (时间, 帧号)
        self.stalled = False
        self.ws = None
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True).start()
        if not ready.wait(10):
            raise RuntimeError('假动作服务器没起来')

    def _run(self, ready):
        asyncio.set_event_loop(self.loop)

        async def main():
            self.quit = asyncio.Event()
            async with websockets.serve(self._handle, '127.0.0.1', 0) as srv:
                self.port = safe_port(srv.sockets[0].getsockname()[1])
                ready.set()
                await self.quit.wait()
        self.loop.run_until_complete(main())

    async def _handle(self, ws):
        self.ws = ws
        await ws.send(json.dumps({'type': 'hello', 'backend': 'ardy', 'model': 'fake', 'fps': self.fps}))
        task = None
        try:
            async for raw in ws:
                kind = json.loads(raw).get('type')
                if kind == 'reset' and task:
                    task.cancel()
                    task = None
                elif kind in ('prompt', 'sequence') and task is None:
                    task = asyncio.create_task(self._frames(ws))
        except websockets.ConnectionClosed:
            pass
        finally:
            if task:
                task.cancel()

    async def _frames(self, ws):
        t0, i = self.loop.time(), 0
        try:
            while True:
                if not self.stalled:
                    data = json.dumps({'type': 'frame', 't': i, 'params': self.params(i)})
                    self.sent.append((time.perf_counter(), i))
                    await ws.send(data)
                i += 1
                await asyncio.sleep(max(0.0, t0 + i / self.fps - self.loop.time()))
        except websockets.ConnectionClosed:
            pass

    def drop(self, politely):
        """断开：politely 是正常关，不然像进程被杀一样直接断。"""
        if politely:
            asyncio.run_coroutine_threadsafe(self.ws.close(), self.loop)
        else:
            self.loop.call_soon_threadsafe(self.ws.transport.abort)

    def close(self):
        self.loop.call_soon_threadsafe(self.quit.set)


class BodyProcess:
    """真的 vrc_body.py。绝不传放行 9000 的那个参数。"""
    def __init__(self, server, sink):
        self.events = []
        self.news = threading.Condition()
        self.p = subprocess.Popen(
            [sys.executable, '-B', BODY, '--server', f'ws://127.0.0.1:{server.port}', '--osc-port', str(safe_port(sink.port)), '--listen-port', '0', '--loco', '1'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
        threading.Thread(target=self._read, daemon=True).start()
        self.wait(lambda e: e['ev'] == 'server' and e['up'])

    def _read(self):
        for line in self.p.stdout:
            with self.news:
                self.events.append(json.loads(line))
                self.news.notify_all()

    def wait(self, pred, secs=20):
        with self.news:
            if not self.news.wait_for(lambda: any(pred(e) for e in self.events), secs):
                raise RuntimeError(f'等了 {secs} 秒没等到，身体说过的话：{self.events[-5:]}')

    def op(self, **kw):
        """发一条 op，返回发之前的时间。"""
        line = json.dumps(kw, ensure_ascii=False) + '\n'
        t = time.perf_counter()
        self.p.stdin.write(line)
        self.p.stdin.flush()
        return t

    def cpu(self):
        """这个进程到现在用掉的 CPU 秒数；这个系统上读不到就是 None。"""
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            t = [wintypes.FILETIME() for _ in range(4)]
            if not ctypes.windll.kernel32.GetProcessTimes(wintypes.HANDLE(int(self.p._handle)), *map(ctypes.byref, t)):
                raise ctypes.WinError()
            return sum((x.dwHighDateTime << 32) + x.dwLowDateTime for x in t[2:]) / 1e7
        try:
            with open(f'/proc/{self.p.pid}/stat', encoding='utf-8') as f:
                fields = f.read().rsplit(')', 1)[1].split()
        except FileNotFoundError:
            return None
        return (int(fields[11]) + int(fields[12])) / os.sysconf('SC_CLK_TCK')

    def close(self):
        if not self.p.stdin.closed:
            self.p.stdin.close()
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


class Rig:
    """三样一起起、一起收。"""
    def __init__(self, params, fps=30, buffer=4 << 20):
        self.sink = OscSink(buffer)
        self.server = MotionServer(fps, params)
        self.body = BodyProcess(self.server, self.sink)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.body.close()
        self.server.close()
        self.sink.close()


def first(msgs, addr, since, pred=lambda v: True):
    """since 以后第一条满足条件的时间，没有就是 None。"""
    return next((t for t, a, v in msgs if t >= since and a == addr and pred(v)), None)
