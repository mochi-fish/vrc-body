# SPDX-License-Identifier: AGPL-3.0-only
# 用当前的重定向代码把录好的动作重算一遍，写成 Unity 预览读的 jsonl。A/B 比的是同一段动作。
# 用法：replay.py <动作目录> <输出目录>。开关走环境变量：
#   RETARGET_ARM_FRAME=chest|pelvis    手臂方向相对胸口还是骨盆
#   RETARGET_REST_ARMS=1               手臂休息角从多段站立现量（换了参考系，原来的常数不对了）。腿和躯干不动
#   RETARGET_ELBOW_ABS=1               手肘不减休息角：avatar 弯多少就是原动作弯多少
#   RETARGET_NEUTRAL=LArmUp:-0.8,RArmUp:-0.8  改站立时 avatar 该摆成的样子（默认是 Gabriel 上游那个 avatar 调的）
import json
import os
import sys

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

import retarget as base  # noqa: E402
import retarget_core as rc  # noqa: E402

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)


def load(path):
    d = np.load(path)
    return {k: d[k] for k in d.files}


rest = dict(rc.CORE_REST)
if os.environ.get('RETARGET_REST_ARMS') == '1':
    stand_dir = os.path.join(R, 'motion', 'stand')
    saved = base.REST_RAD
    base.REST_RAD = {}
    sums, count = {}, 0
    for fn in sorted(os.listdir(stand_dir)):
        m = load(os.path.join(stand_dir, fn))
        for i in range(60, m['joints'].shape[0]):
            ang = rc.extract_angles_core(m['rotmats'][i], m['joints'][i], m['heading'][i])
            count += 1
            for k, v in ang.items():
                if not k.startswith('_'):
                    sums[k] = sums.get(k, 0.0) + v
    base.REST_RAD = saved
    for k in sums:
        if 'Arm' in k:
            rest[k] = sums[k] / count
if os.environ.get('RETARGET_ELBOW_ABS') == '1':
    rest['LElbow'] = 0.0
    rest['RElbow'] = 0.0
rc.CORE_REST = rest
for kv in filter(None, os.environ.get('RETARGET_NEUTRAL', '').split(',')):
    k, v = kv.split(':')
    base.NEUTRAL[k] = float(v)
print('rest', {k: round(rest[k], 3) for k in sorted(rest) if 'Arm' in k or 'Elbow' in k}, flush=True)

for fn in sorted(os.listdir(src)):
    if not fn.endswith('.npz') or fn.startswith('00-'):
        continue
    m = load(os.path.join(src, fn))
    fps = int(m['fps']) if 'fps' in m else 20  # Kimodo 录的是 30 fps
    r = rc.CoreRetargeter(os.path.join(MS, 'muscle_ranges.json'), fps=fps)
    lines = []
    for i in range(m['joints'].shape[0]):
        p = r.frame_to_params(m['joints'][i], m['rotmats'][i], m['heading'][i], m['root_pos'][i], m['smooth_root'][i])
        lines.append(json.dumps({'type': 'frame', 't': i, 'params': {**{k: float(v) for k, v in p.items()}, '_fps': float(fps)}, 'smplx': {'joints': m['joints'][i].reshape(-1).tolist(), 'rots': np.round(m['rotmats'][i].reshape(-1), 5).tolist()}}))
    with open(os.path.join(out, fn.replace('.npz', '.jsonl')), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    print(fn, len(lines), flush=True)
print('replay-done', flush=True)
