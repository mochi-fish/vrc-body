# SPDX-License-Identifier: AGPL-3.0-only
# 胯部接手：每段动作里有几帧脊柱够不着、胯部俯仰改了多少。用法：takeover_check.py <动作目录>
import os
import sys

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

import arm_calib as ac  # noqa: E402
import retarget_core as rc  # noqa: E402

src = sys.argv[1]
for fn in sorted(os.listdir(src)):
    if not fn.endswith('.npz'):
        continue
    m = np.load(os.path.join(src, fn))
    rows = []
    for on in (False, True):
        ac.HIP_TAKEOVER = on
        r = rc.CoreRetargeter(os.path.join(MS, 'muscle_ranges.json'), fps=20)
        rows.append([r.frame_to_params(m['joints'][i], m['rotmats'][i], m['heading'][i], m['root_pos'][i], m['smooth_root'][i]) for i in range(m['joints'].shape[0])])
    d = np.array([b['HipsPitch'] - a['HipsPitch'] for a, b in zip(*rows)]) * 180
    pitch = np.array([a['HipsPitch'] for a in rows[0]]) * 180
    moved = int((np.abs(d) > 1).sum())
    print(f"{fn[:-4]:14s} frames {len(d)}, takeover > 1 deg in {moved}, max change {np.abs(d).max():.0f} deg, pitch before {pitch.min():+.0f}..{pitch.max():+.0f}, after {(pitch + d).min():+.0f}..{(pitch + d).max():+.0f}")
