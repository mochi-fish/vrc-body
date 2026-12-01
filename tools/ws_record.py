# SPDX-License-Identifier: AGPL-3.0-only
# 录线上动作：站 3 秒，再发提示录若干秒，存成 replay 一样的 jsonl（服务器要开 RAW_ROTS=1）。
# 只留胯部俯仰或侧倾超过 0.7 的那几次，外加第一次正常的做对照。不发 OSC。
# 用法：.venv/Scripts/python.exe tools/ws_record.py <主机> <次数> <输出目录> "<提示>"
import asyncio
import json
import os
import sys

import websockets


async def trial(host, prompt, seconds=14):
    lines = []
    async with websockets.connect(f'ws://{host}:{os.environ.get("MOTION_PORT", "8765")}', max_size=None) as ws:
        await ws.recv()
        await ws.send(json.dumps({'type': 'prompt', 'text': 'a person stands still'}))
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        sent = False
        while loop.time() - t0 < seconds + 3:
            msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if msg.get('type') != 'frame':
                continue
            if not sent and loop.time() - t0 > 3:
                await ws.send(json.dumps({'type': 'prompt', 'text': prompt}))
                sent = True
            raw = msg.get('smplx') or {}
            if 'rots' not in raw:
                raise SystemExit('no rotations in frames: start the server with RAW_ROTS=1')
            lines.append({'type': 'frame', 't': len(lines), 'params': msg['params'], 'smplx': {'joints': raw['joints'], 'rots': raw['rots']}})
        await ws.send(json.dumps({'type': 'reset'}))
    return lines


async def main():
    host, n, out, prompt = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
    os.makedirs(out, exist_ok=True)
    kept_normal = False
    for k in range(n):
        lines = await trial(host, prompt)
        flips = sum(1 for x in lines if abs(x['params']['HipsPitch']) > 0.7 or abs(x['params']['HipsRoll']) > 0.7)
        keep = flips > 0 or not kept_normal
        print(f'trial {k + 1}: frames {len(lines)}, flipped frames {flips}{" (kept)" if keep else ""}')
        if keep:
            kept_normal = kept_normal or flips == 0
            with open(os.path.join(out, f'{k + 1:02d}-{"flip" if flips else "ok"}.jsonl'), 'w', encoding='utf-8') as f:
                f.write('\n'.join(json.dumps(x) for x in lines) + '\n')


asyncio.run(main())
