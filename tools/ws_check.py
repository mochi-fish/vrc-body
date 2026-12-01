# SPDX-License-Identifier: AGPL-3.0-only
# 不进 VRChat 自测服务器：连上，发一个提示，收 12 秒帧，报帧率、最大间隔和几个参数的范围。不发 OSC。
# 用法：.venv/Scripts/python.exe tools/ws_check.py [主机]
import asyncio
import json
import os
import sys
import time

import websockets


async def main():
    host = sys.argv[1] if len(sys.argv) > 1 else '127.0.0.1'
    async with websockets.connect(f'ws://{host}:{os.environ.get("MOTION_PORT", "8765")}', max_size=None) as ws:
        hello = json.loads(await ws.recv())
        print('hello', {k: hello.get(k) for k in ('backend', 'model', 'fps')})
        await ws.send(json.dumps({'type': 'prompt', 'text': sys.argv[2] if len(sys.argv) > 2 else 'a person claps their hands'}))
        times, seen = [], {}
        end = time.monotonic() + 12
        while time.monotonic() < end:
            msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if msg.get('type') != 'frame':
                continue
            times.append(time.monotonic())
            for k, v in msg['params'].items():
                lo, hi = seen.get(k, (v, v))
                seen[k] = (min(lo, v), max(hi, v))
        await ws.send(json.dumps({'type': 'reset'}))
    gaps = [b - a for a, b in zip(times, times[1:])]
    print(f'frames {len(times)} in 12 s, fps {len(times) / 12:.1f}, max gap {max(gaps) * 1000:.0f} ms')
    for k in ('HipsPitch', 'HipsRoll', 'HipsY', 'SpineFB', 'LLegFB', 'LKnee', 'LLegTW', 'RLegTW'):
        print(k, 'missing' if k not in seen else f'{seen[k][0]:+.2f}..{seen[k][1]:+.2f}')


asyncio.run(main())
