# SPDX-License-Identifier: AGPL-3.0-only
# 重定向一帧要多久（实时预算：每 8 帧一块、一帧 50 ms）。用法：time_retarget.py <动作文件>
import os
import statistics
import sys
import time

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

import retarget_core as rc  # noqa: E402

m = np.load(sys.argv[1])
r = rc.CoreRetargeter(os.path.join(MS, 'muscle_ranges.json'), fps=20)
times = []
for i in range(m['joints'].shape[0]):
    t = time.perf_counter()
    r.frame_to_params(m['joints'][i], m['rotmats'][i], m['heading'][i], m['root_pos'][i], m['smooth_root'][i])
    times.append((time.perf_counter() - t) * 1000)
print('retarget ms per frame: median', round(statistics.median(times), 2), 'max', round(max(times), 2))
