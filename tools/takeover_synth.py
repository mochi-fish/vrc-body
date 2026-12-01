# SPDX-License-Identifier: AGPL-3.0-only
# 胯部接手的合成验证：把坐姿的骨盆再往后转 80 度、胸口不动（脊柱要往前弯得更多，表里够不着），
# 比开关两种情况下 avatar 胸口的朝向和原动作差多少，以及胯部俯仰参数。用法：takeover_synth.py <动作目录> <文件名>
import math
import os
import sys

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

import arm_calib as ac  # noqa: E402
import retarget_core as rc  # noqa: E402

m = np.load(os.path.join(sys.argv[1], sys.argv[2]))
c = ac.get()


def rx(a):
    return np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])


def chest_error(out, r_c, yaw):
    """avatar 胸口的世界朝向（按输出的胯部俯仰侧倾和脊柱表）和原动作胸口差多少度。"""
    t = -yaw
    fwd_w = np.array([math.sin(t), 0.0, math.cos(t)])
    face = np.stack([np.cross(ac.UP, fwd_w), ac.UP, fwd_w], axis=1)
    p, q = out['HipsPitch'] * math.pi, out['HipsRoll'] * math.pi
    # 上游的拆法：先俯仰（绕左右轴，前倾为正），再绕俯仰后的前后轴侧倾
    hips = face @ rx(-p) @ np.array([[math.cos(q), -math.sin(q), 0], [math.sin(q), math.cos(q), 0], [0, 0, 1]]).T
    got = ac._orth(ac._mat(c.spine_grid.sample3(c.spine, out['SpineFB'], out['SpineLR'], out['SpineTW'])[0]))
    chest = hips @ ac.FLIP @ got @ ac.FLIP
    return math.degrees(math.acos(max(-1, min(1, (np.trace(chest.T @ r_c) - 1) / 2))))


for i in range(0, m['joints'].shape[0], 30):
    rot = m['rotmats'][i].copy()
    left = rot[0][:, 0]
    tilt = ac._axis_rot(left, math.radians(-80))  # 骨盆再往后转 80 度
    rot[0] = tilt @ rot[0]
    res = []
    for on in (False, True):
        ac.HIP_TAKEOVER = on
        r = rc.CoreRetargeter(os.path.join(MS, 'muscle_ranges.json'), fps=20)
        out = r.frame_to_params(m['joints'][i], rot, m['heading'][i], m['root_pos'][i], m['smooth_root'][i])
        res.append((out['HipsPitch'] * 180, out['SpineFB'], chest_error(out, rot[4], out['_yaw'])))
    print(f"frame {i:3d}: off pitch {res[0][0]:+5.0f} spineFB {res[0][1]:+.2f} chest err {res[0][2]:5.1f} | on pitch {res[1][0]:+5.0f} spineFB {res[1][1]:+.2f} chest err {res[1][2]:5.1f}")
