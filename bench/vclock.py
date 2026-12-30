# SPDX-License-Identifier: AGPL-3.0-only
# 假时钟：在跑分进程里跑 vrc_body.Body 真正的 sender、server_loop、chat_loop、handle，只把时间、网络换掉。
# 十秒的看门狗几十毫秒就跑完，同样的剧本每次结果一字不差，所以能拿来卡 CI。真时间下的快慢由 cases_body.py 量。
import asyncio
import json
import selectors
import time
from types import SimpleNamespace
from unittest import mock

import websockets

import vrc_body

SPIN = 0.0001  # 事件循环空转一圈算 0.1 毫秒。sender 最后几毫秒是空转着等的，时间不往前走它就出不来


class _Selector(selectors.DefaultSelector):
    now = 1000.0
    turns = 0  # 事件循环转了几圈。空转着等，这个数就会涨得很快

    def select(self, timeout=None):
        self.turns += 1
        # 没有真的网络可等：睡多久就把钟拨多久
        self.now += max(timeout or 0.0, SPIN)
        return super().select(0)


class _Loop(asyncio.SelectorEventLoop):
    def __init__(self):
        self._clock = _Selector()
        super().__init__(self._clock)

    def time(self):
        return self._clock.now


class Stage:
    """剧本能用的东西。now()、sleep()、op() 都按假时钟走。"""
    def __init__(self, loop, fps):
        self.now, self.sleep, self.fps = loop.time, asyncio.sleep, fps
        self.turns = lambda: loop._clock.turns
        self.osc = []      # (时间, 地址, 值)：身体发给 VRChat 的
        self.events = []   # (时间, ev, 字段)：身体说给桥的
        self.asked = []    # (时间, 消息)：身体发给动作服务器的
        self.links = 0     # 连了几次动作服务器
        self.inbox = None

    async def op(self, **kw):
        await self.body.handle(json.dumps(kw))

    def frame(self, params):
        self.inbox.put_nowait(json.dumps({'type': 'frame', 't': 0, 'params': params}))

    def hang_up(self):
        self.inbox.put_nowait(None)

    def sent(self, addr, since=0.0):
        return [(t, v) for t, a, v in self.osc if a == addr and t >= since]

    def said(self, ev, since=0.0, **want):
        return [t for t, e, kw in self.events if e == ev and t >= since and all(kw.get(k) == v for k, v in want.items())]

    # 假连接：websockets.connect(...) 换成它，body.server_loop 用到的几样
    def connect(self, *_, **__):
        return self

    async def __aenter__(self):
        self.links += 1
        self.inbox = asyncio.Queue()
        self.inbox.put_nowait(json.dumps({'type': 'hello', 'model': 'fake', 'fps': self.fps}))
        return self

    async def __aexit__(self, *_):
        pass

    async def recv(self):
        return await self.inbox.get()

    async def send(self, raw):
        self.asked.append((self.now(), json.loads(raw)))

    async def close(self):
        self.hang_up()

    def __aiter__(self):
        return self

    async def __anext__(self):
        raw = await self.inbox.get()
        if raw is None:
            raise StopAsyncIteration
        return raw


def play(script, fps=30, loco=1):
    """跑一遍剧本（async 函数，收 Stage），返回 Stage。"""
    loop = _Loop()
    st = Stage(loop, fps)
    clock = SimpleNamespace(monotonic=loop.time, strftime=time.strftime)

    async def main():
        body = st.body = vrc_body.Body(SimpleNamespace(osc_host='127.0.0.1', osc_port=19020, server='ws://fake', loco=loco))
        body.osc.close()  # 一个包都不真发
        body.osc = SimpleNamespace(send_message=lambda addr, v: st.osc.append((loop.time(), addr, v)))
        tasks = [asyncio.create_task(c) for c in (body.sender(), body.server_loop(), body.chat_loop())]  # 和 main() 起的一样
        await asyncio.sleep(0.1)
        try:
            await script(st)
        finally:
            for t in tasks:
                if t.done() and t.exception():
                    raise t.exception()
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    with mock.patch.object(vrc_body, 'time', clock), mock.patch.object(vrc_body, 'log', lambda _: None), \
            mock.patch.object(vrc_body, 'out', lambda ev, **kw: st.events.append((loop.time(), ev, kw))), \
            mock.patch.object(websockets, 'connect', st.connect):
        try:
            loop.run_until_complete(main())
        finally:
            loop.close()
    return st
