# SPDX-License-Identifier: AGPL-3.0-only
# 录几段站立，给量手臂休息姿势用。单段站立是随机的，会把一次的姿势当成常数。用法：record_stand.py <输出目录> [段数]
import os
import sys

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
os.environ.setdefault('HF_HOME', os.path.join(R, 'hf'))
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

from ardy_engine import ArdyEngine  # noqa: E402

out = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 8
os.makedirs(out, exist_ok=True)
e = ArdyEngine(model='core8', steps=10)
KEYS = ['joints', 'rotmats', 'heading', 'root_pos', 'smooth_root']
for i in range(n):
    e.reset()
    e.set_prompt('a person stands still')
    frames = [e.next_frame() for _ in range(200)]
    np.savez(os.path.join(out, f'stand-{i}.npz'), **{k: np.stack([np.asarray(f[k]) for f in frames]) for k in KEYS})
    print('stand', i, flush=True)
print('stand-done', flush=True)
os._exit(0)
