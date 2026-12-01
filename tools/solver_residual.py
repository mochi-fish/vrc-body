# SPDX-License-Identifier: AGPL-3.0-only
# 只跑求解，不进 Unity：解出来的手臂、大腿方向和要的差多少，参数顶到头的比例。分清是表解不出来，还是别的问题。
# 用法：solver_residual.py <动作目录>
import os
import sys

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

import arm_calib as ac  # noqa: E402

c = ac.get()
src = sys.argv[1]
for fn in sorted(os.listdir(src)):
    if not fn.endswith('.npz') or fn.startswith('00-'):
        continue
    m = np.load(os.path.join(src, fn))
    st = {}
    res = {k: [] for k in ('Lu', 'Lf', 'Ru', 'Rf')}
    sat = {k: 0 for k in ('LArmUp', 'LArmFB', 'LArmTW', 'LElbow', 'RArmUp', 'RArmFB', 'RArmTW', 'RElbow')}
    n = m['joints'].shape[0]
    for i in range(n):
        J, Rm = m['joints'][i], m['rotmats'][i]
        to_chest = c.c0 @ ac.FLIP @ Rm[ac.SPINE3].T
        for side, sh, el, wr, he in ac.ARMS:
            u = ac._norm(to_chest @ (J[el] - J[sh]))
            f = ac._norm(to_chest @ (J[wr] - J[el]))
            a, b, tw, elbow, up, fr, nn = c.solve_arm(side, u, f, st)
            res[side + 'u'].append(np.degrees(ac._angle(u, up)))
            res[side + 'f'].append(np.degrees(ac._angle(f, fr)))
            for name, v in (('ArmUp', a), ('ArmFB', b), ('ArmTW', tw), ('Elbow', elbow)):
                if abs(v) > 0.98:
                    sat[side + name] += 1
    row = ' '.join(f"{k}={np.mean(v):.1f}/{np.percentile(v, 95):.0f}/{np.max(v):.0f}" for k, v in res.items())
    print(fn[:-4], row, {k: round(v * 100 / n) for k, v in sat.items() if v})
