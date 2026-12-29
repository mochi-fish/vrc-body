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

PARAMS = ('LArmUp', 'LArmFB', 'LArmTW', 'LElbow', 'RArmUp', 'RArmFB', 'RArmTW', 'RElbow')


def residual(c, m):
    """一段动作（joints、rotmats）逐帧解手臂。返回（上臂 u、前臂 f 差多少度，每个参数顶到头的帧数）。bench/cases_calib.py 也用它。"""
    st = {}
    res = {k: [] for k in ('Lu', 'Lf', 'Ru', 'Rf')}
    sat = dict.fromkeys(PARAMS, 0)
    for J, Rm in zip(m['joints'], m['rotmats']):
        # 和 ArmCalib.apply 一样：表里没有躯干时用 rest_pose.json 的胸口朝向
        to_chest = c.c0 @ ac.FLIP @ Rm[ac.SPINE3].T if c.c0 is not None else ac.FLIP @ c.chest_rest @ Rm[ac.SPINE3].T
        for side, sh, el, wr, he in ac.ARMS:
            u = ac._norm(to_chest @ (J[el] - J[sh]))
            f = ac._norm(to_chest @ (J[wr] - J[el]))
            a, b, tw, elbow, up, fr, nn = c.solve_arm(side, u, f, st)
            res[side + 'u'].append(np.degrees(ac._angle(u, up)))
            res[side + 'f'].append(np.degrees(ac._angle(f, fr)))
            for name, v in (('ArmUp', a), ('ArmFB', b), ('ArmTW', tw), ('Elbow', elbow)):
                if abs(v) > 0.98:
                    sat[side + name] += 1
    return res, sat


def main():
    c = ac.get()
    src = sys.argv[1]
    for fn in sorted(os.listdir(src)):
        if not fn.endswith('.npz') or fn.startswith('00-'):
            continue
        m = np.load(os.path.join(src, fn))
        res, sat = residual(c, m)
        n = m['joints'].shape[0]
        row = ' '.join(f"{k}={np.mean(v):.1f}/{np.percentile(v, 95):.0f}/{np.max(v):.0f}" for k, v in res.items())
        print(fn[:-4], row, {k: round(v * 100 / n) for k, v in sat.items() if v})


if __name__ == '__main__':
    main()
