# SPDX-License-Identifier: AGPL-3.0-only
# 查倒立：连着发几次提示，每帧记 HipsPitch、HipsRoll，以及原动作胯部朝向和 heading（_yaw）差多少度。不发 OSC。
# 用法：.venv/Scripts/python.exe tools/ws_flip_check.py <主机> <次数> "<提示>"
import asyncio
import json
import math
import os
import sys

import websockets


async def trial(host, prompt, seconds=14):
    rows = []
    async with websockets.connect(f'ws://{host}:{os.environ.get("MOTION_PORT", "8765")}', max_size=None) as ws:
        await ws.recv()
        await ws.send(json.dumps({'type': 'prompt', 'text': 'a person stands still'}))
        t0 = asyncio.get_running_loop().time()
        sent = False
        while asyncio.get_running_loop().time() - t0 < seconds + 3:
            msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if msg.get('type') != 'frame':
                continue
            if not sent and asyncio.get_running_loop().time() - t0 > 3:
                await ws.send(json.dumps({'type': 'prompt', 'text': prompt}))
                sent = True
            p = msg['params']
            j = msg.get('smplx', {}).get('joints')
            diff = None
            if j:
                # 胯部朝向：左右大腿根连线的法向（原动作 +x 是左，y 向上），和 heading 比
                lx, lz = j[23 * 3], j[23 * 3 + 2]
                rx, rz = j[19 * 3], j[19 * 3 + 2]
                ax, az = lx - rx, lz - rz  # 从右到左
                fwd = math.atan2(-az, ax)  # 朝前的方向角，和 heading 同一个约定：(cos, sin) = (z, x)
                head = -p['_yaw']
                diff = math.degrees((fwd - head + math.pi) % (2 * math.pi) - math.pi)
            up = None
            if j:
                hx, hy, hz = j[0], j[1], j[2]
                sx, sy, sz = j[12], j[13], j[14]
                n = math.sqrt((sx - hx) ** 2 + (sy - hy) ** 2 + (sz - hz) ** 2) or 1
                up = (sy - hy) / n
            rows.append((p['HipsPitch'], p['HipsRoll'], diff, up, max(j[1::3]) - min(j[1::3]) if j else None, j[1] if j else None))
        await ws.send(json.dumps({'type': 'reset'}))
    return rows


async def main():
    host, n, prompt = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    for k in range(n):
        rows = await trial(host, prompt)
        pitch = [r[0] for r in rows]
        diffs = [abs(r[2]) for r in rows if r[2] is not None]
        flips = sum(1 for r in rows if abs(r[0]) > 0.7 or abs(r[1]) > 0.7)
        print(f'trial {k + 1}: frames {len(rows)}, pitch {min(pitch):+.2f}..{max(pitch):+.2f}, '
              f'|facing - heading| max {max(diffs) if diffs else float("nan"):.0f} deg, frames with |pitch| or |roll| > 0.7: {flips}')
        flipped = [r for r in rows if abs(r[0]) > 0.7]
        if flipped:
            ups = [r[3] for r in flipped if r[3] is not None]
            print('   when |pitch| > 0.7: spine up-component (joints) min', round(min(ups), 2), 'max', round(max(ups), 2), '| hips height', round(min(r[5] for r in flipped), 2), '..', round(max(r[5] for r in flipped), 2))
        big = [(i, r) for i, r in enumerate(rows) if r[2] is not None and abs(r[2]) > 90]
        if big:
            print('   facing off by >90 deg at frames', [i for i, _ in big[:8]], 'pitch there', [round(r[0], 2) for _, r in big[:8]])


asyncio.run(main())
