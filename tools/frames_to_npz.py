# SPDX-License-Identifier: AGPL-3.0-only
# 把录好的帧（jsonl，里面有原动作的关节位置和旋转）还原成 replay.py 读的 npz，好在另一台机器上（比如本机 WSL）重算。
# 朝向从 _yaw 还原，平滑根位置从 _x、_y 还原，都是精确的；root_pos 用胯部关节，它只进上游的 HipsY，地面解会覆盖。
# 用法：frames_to_npz.py <帧目录> <输出目录>
import json
import os
import sys

import numpy as np

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
for fn in sorted(os.listdir(src)):
    if not fn.endswith('.jsonl'):
        continue
    frames = [json.loads(line) for line in open(os.path.join(src, fn), encoding='utf-8') if line.strip()]
    if not frames or 'rots' not in frames[0].get('smplx', {}):
        print('skip, no rotations:', fn)
        continue
    joints = np.array([f['smplx']['joints'] for f in frames], dtype=np.float64).reshape(len(frames), 27, 3)
    rotmats = np.array([f['smplx']['rots'] for f in frames], dtype=np.float64).reshape(len(frames), 27, 3, 3)
    # 存的时候只留了 5 位小数，正交化一下
    u, _, vt = np.linalg.svd(rotmats)
    rotmats = u @ vt
    t = -np.array([f['params']['_yaw'] for f in frames])
    heading = np.stack([np.cos(t), np.sin(t)], axis=1)
    smooth = np.stack([-np.array([f['params']['_x'] for f in frames]), np.zeros(len(frames)), np.array([f['params']['_y'] for f in frames])], axis=1)
    np.savez(os.path.join(out, fn.replace('.jsonl', '.npz')), prompt=np.array(''), joints=joints, rotmats=rotmats,
             heading=heading, root_pos=joints[:, 0, :].copy(), smooth_root=smooth)
    print(fn, len(frames))
