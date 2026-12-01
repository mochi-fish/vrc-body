# SPDX-License-Identifier: AGPL-3.0-only
# 量原始动作站立时胸口、胯部的朝向（去掉整体朝向）和脚与小腿的夹角，写 rest_pose.json。用法：measure_chest.py <站立动作目录> <输出 json>
import json
import os
import sys

import numpy as np

HIPS, SPINE3 = 0, 4
FEET = {'L': (24, 25, 26), 'R': (20, 21, 22)}
src, out = sys.argv[1], sys.argv[2]
UP = np.array([0.0, 1.0, 0.0])
totals = {'chest': np.zeros((3, 3)), 'hips': np.zeros((3, 3))}
foot = {'L': 0.0, 'R': 0.0}
lowest = 0.0
n = 0


def unit(v):
    return v / np.linalg.norm(v)


for fn in sorted(os.listdir(src)):
    d = np.load(os.path.join(src, fn))
    R, H, J = d['rotmats'], d['heading'], d['joints']
    for i in range(60, R.shape[0]):
        fwd = unit(np.array([H[i][1], 0.0, H[i][0]]))
        left = np.cross(UP, fwd)
        face = np.stack([left, UP, fwd], axis=1)
        totals['chest'] += face.T @ R[i][SPINE3]
        totals['hips'] += face.T @ R[i][HIPS]
        for s, (knee, ankle, toe) in FEET.items():
            foot[s] += float(np.arccos(np.clip(unit(J[i][ankle] - J[i][knee]) @ unit(J[i][toe] - J[i][ankle]), -1, 1)))
        lowest += min(float(J[i][j][1]) for j in (25, 26, 21, 22))
        n += 1
res = {'foot': {s: v / n for s, v in foot.items()}, 'lowest': lowest / n}
print('lowest foot joint at stand', round(lowest / n, 3))
for k, v in totals.items():
    u, _, vt = np.linalg.svd(v / n)
    res[k] = (u @ vt).tolist()
    print(k, 'angle from identity deg', round(float(np.degrees(np.arccos((np.trace(u @ vt) - 1) / 2))), 1))
with open(out, 'w') as f:
    json.dump(res, f)
print('foot rest deg', {s: round(float(np.degrees(v)), 1) for s, v in res['foot'].items()}, 'frames', n)
