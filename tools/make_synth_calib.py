# SPDX-License-Identifier: AGPL-3.0-only
# 生成 calib/example/ 下的合成表：格式和 tools/calibrate.sh 量出来的一样（只有手臂那几项），数是公式算的，不来自任何 avatar。
# 用途：看格式、给 server/arm_calib.py 做加载测试（tools/test_calib_example.py）。拿它驱动真的 avatar 不会好看。
# 格式说明见 docs/calib-format.md。用法：python tools/make_synth_calib.py [输出目录，缺省 calib/example]
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), 'calib', 'example')
N = 9  # 量出来的表是 41
grid = [round(-1 + 2 * i / (N - 1), 4) for i in range(N)]


def unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return [round(x / n, 5) for x in v]


def arm(side):
    # Unity 坐标：y 向上，avatar 朝 +z，左手在 -x。ArmUp 管抬起（-1 垂下约 80 度，+1 举起约 80 度），ArmFB 管前后（±60 度）。
    sx = -1.0 if side == 'L' else 1.0
    u, f0 = [], []
    for a in grid:
        ru, rf = [], []
        for b in grid:
            el, sw = math.radians(80) * a, math.radians(60) * b
            up = [sx * math.cos(el) * math.cos(sw), math.sin(el), math.cos(el) * math.sin(sw)]
            ru.append(unit(up))
            # 手肘在 bentElbow 时前臂的方向：从上臂往前弯 40 度
            fwd = [0.0, 0.0, 1.0]
            d = sum(x * y for x, y in zip(up, fwd))
            perp = unit([y - d * x for x, y in zip(up, fwd)])
            k = math.radians(40)
            rf.append(unit([math.cos(k) * x + math.sin(k) * y for x, y in zip(up, perp)]))
        u.append(ru)
        f0.append(rf)
    # 手肘参数 -1..1 对应弯 0..约 140 度（弧度，单调）
    bend = [round((g + 1) / 2 * math.radians(140), 5) for g in grid]
    return {'twistGain': 1.4 if side == 'L' else -1.4, 'bend': bend, 'u': u, 'f0': f0}


table = {'avatar': 'synthetic-example', 'bentElbow': -0.3, 'grid': grid, 'L': arm('L'), 'R': arm('R')}
# 原始动作站立时的朝向（单位阵 = 和 T-pose 一样），脚和小腿的夹角（弧度），最低点（米）
rest = {'foot': {'L': 1.4, 'R': 1.4}, 'lowest': 0.0,
        'chest': [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        'hips': [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, 'arm_calib.json'), 'w', encoding='utf-8', newline='\n') as f:
    json.dump(table, f, separators=(',', ':'))
    f.write('\n')
with open(os.path.join(out, 'rest_pose.json'), 'w', encoding='utf-8', newline='\n') as f:
    json.dump(rest, f)
    f.write('\n')
print('wrote', out)
