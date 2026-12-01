# SPDX-License-Identifier: AGPL-3.0-only
# 合成一段「骨盆后倾超出脊柱能弯的范围」的动作：坐姿的骨盆旋转从 0 渐变到再往后 80 度，胸口和其余骨头不动。
# 给 takeover_synth.py 用。用法：make_synth_tilt.py <源 npz，如 m1 里的 03-sit.npz> <输出目录>
import math
import os
import sys

import numpy as np

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
m = dict(np.load(src))
rot = m['rotmats'].copy()
n = rot.shape[0]
for i in range(n):
    k = min(1.0, i / (n * 0.5))
    axis = rot[i, 0][:, 0]  # 骨盆自己的左右轴
    a = math.radians(-80 * k)
    kx = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    r = np.eye(3) + math.sin(a) * kx + (1 - math.cos(a)) * (kx @ kx)
    rot[i, 0] = r @ rot[i, 0]
m['rotmats'] = rot
np.savez(os.path.join(out, '03-sit-tilt.npz'), **m)
print('written', n)
