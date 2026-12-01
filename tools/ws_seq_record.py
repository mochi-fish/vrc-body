# SPDX-License-Identifier: AGPL-3.0-only
# 按一串提示录线上动作（服务器要开 RAW_ROTS=1），存成 replay 一样的 jsonl。只留胯部俯仰或侧倾超过 0.6 的那几次。不发 OSC。
# 用法：.venv/Scripts/python.exe tools/ws_seq_record.py <主机> <次数> <输出目录> "<提示1>|<提示2>|..." [每段秒数]
import asyncio
import json
import os
import sys

import websockets


async def trial(host, prompts, seg):
    lines = []
    async with websockets.connect(f'ws://{host}:{os.environ.get("MOTION_PORT", "8765")}', max_size=None) as ws:
        await ws.recv()
        loop = asyncio.get_running_loop()
        for k, prompt in enumerate(prompts):
            await ws.send(json.dumps({'type': 'prompt', 'text': prompt}))
            t0 = loop.time()
            while loop.time() - t0 < (seg + 4 if k == len(prompts) - 1 else seg):
                msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
                if msg.get('type') != 'frame':
                    continue
                raw = msg.get('smplx') or {}
                if 'rots' not in raw:
                    raise SystemExit('no rotations in frames: start the server with RAW_ROTS=1')
                lines.append({'type': 'frame', 't': len(lines), 'prompt': k, 'params': msg['params'], 'smplx': {'joints': raw['joints'], 'rots': raw['rots']}})
        await ws.send(json.dumps({'type': 'reset'}))
    return lines


async def main():
    host, n, out, prompts = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4].split('|')
    seg = float(sys.argv[5]) if len(sys.argv) > 5 else 12
    os.makedirs(out, exist_ok=True)
    for k in range(n):
        lines = await trial(host, prompts, seg)
        flips = [x for x in lines if abs(x['params']['HipsPitch']) > 0.6 or abs(x['params']['HipsRoll']) > 0.6]
        ups = []
        for x in flips:
            j = x['smplx']['joints']
            dx, dy, dz = j[12] - j[0], j[13] - j[1], j[14] - j[2]
            ups.append(dy / ((dx * dx + dy * dy + dz * dz) ** 0.5 or 1))
        note = f', raw spine up-component {min(ups):.2f}..{max(ups):.2f}' if ups else ''
        print(f'trial {k + 1}: frames {len(lines)}, frames with |pitch| or |roll| > 0.6: {len(flips)}{note}', flush=True)
        if flips:
            with open(os.path.join(out, f'{k + 1:02d}-flip.jsonl'), 'w', encoding='utf-8') as f:
                f.write('\n'.join(json.dumps(x) for x in lines) + '\n')


asyncio.run(main())
