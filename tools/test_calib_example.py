# SPDX-License-Identifier: AGPL-3.0-only
# server/arm_calib.py 能不能读 calib/example/ 的合成表、解得回去：只要 numpy，不要动作服务器、Unity、VRChat。
# 1. 表加载上，avatar 名对；2. 表里的格点方向反解回原来的参数；3. 走一遍 apply()，手臂四个参数解对。
# 用法：python -B tools/test_calib_example.py
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.environ['RETARGET_ARM_CALIB'] = os.path.join(ROOT, 'calib', 'example', 'arm_calib.json')
sys.path.insert(0, os.path.join(ROOT, 'server'))
import arm_calib  # noqa: E402

failed = 0


def ok(cond, name):
    global failed
    print(('PASS ' if cond else 'FAIL ') + name)
    if not cond:
        failed += 1


calib = arm_calib.get()
ok(calib is not None and calib.avatar == 'synthetic-example', 'a) 合成表加载上')
ok(calib.spine is None and calib.head is None and calib.wrist is None and calib.leg_mode == 'off', 'b) 只有手臂：别的部分都退回')

g = calib.grid.v
worst = 0.0
for side in 'LR':
    t = calib.arms[side]
    for i in range(1, len(g) - 1):
        for j in range(1, len(g) - 1):
            a, b = calib.grid.solve2(t['u'], t['u'][i, j], None)
            worst = max(worst, abs(a - g[i]), abs(b - g[j]))
ok(worst < 0.02, f'c) 格点方向反解回参数（最大误差 {worst:.4f}）')

# apply()：胯、胸、头都是单位阵，手臂摆在表里某个格点、手肘弯 70 度、不扭
FLIP = np.diag([-1.0, 1.0, 1.0])
joints = np.zeros((27, 3))
rotmats = np.tile(np.eye(3), (27, 1, 1))
want = {}
for side, sh, el, wr, he in arm_calib.ARMS:
    i, j = (6, 3) if side == 'L' else (2, 5)
    t = calib.arms[side]
    up = arm_calib._norm(t['u'][i, j])
    f0 = t['f0'][i, j]
    w0 = arm_calib._norm(f0 - float(f0 @ up) * up)
    k = math.radians(70)
    fo = math.cos(k) * up + math.sin(k) * w0
    joints[sh] = [0.2 if side == 'R' else -0.2, 1.4, 0.0]
    joints[el] = joints[sh] + 0.28 * (FLIP @ up)
    joints[wr] = joints[el] + 0.25 * (FLIP @ fo)
    joints[he] = joints[wr] + 0.08 * (FLIP @ fo)
    want[side] = (g[i], g[j])
for side, hip, knee, ankle, toe in arm_calib.LEGS:
    x = 0.1 if side == 'R' else -0.1
    joints[hip], joints[knee], joints[ankle], joints[toe] = [x, 0.9, 0], [x, 0.5, 0], [x, 0.08, 0], [x, 0.02, 0.12]


class FakeRetargeter:
    pass


names = [s + n for s in 'LR' for n in ('ArmUp', 'ArmFB', 'ArmTW', 'Elbow', 'WristUD', 'WristIO')]
out = {n: 0.0 for n in names}
calib.apply(FakeRetargeter(), out, joints, rotmats)
for side in 'LR':
    a, b = want[side]
    ok(abs(out[side + 'ArmUp'] - a) < 0.02 and abs(out[side + 'ArmFB'] - b) < 0.02,
       f'd) {side} 手臂朝向解对（{out[side + "ArmUp"]:+.3f},{out[side + "ArmFB"]:+.3f} 要 {a:+.3f},{b:+.3f}）')
    ok(abs(out[side + 'Elbow'] - 0.0) < 0.02, f'e) {side} 手肘弯 70 度解成 0（{out[side + "Elbow"]:+.3f}）')
    ok(abs(out[side + 'ArmTW']) < 0.02, f'f) {side} 不扭（{out[side + "ArmTW"]:+.3f}）')
print(f'done, {failed} failed')
sys.exit(1 if failed else 0)
