# SPDX-License-Identifier: AGPL-3.0-only
# 胯高模型在真实动作上准不准：拿渲染出来的 csv（avatar 胯骨实际高度）和模型预测比。tau 要是 0，否则有滞后。
# 用法：hip_check.py <帧目录> <渲染目录>
import csv
import json
import os
import sys

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

import arm_calib as ac  # noqa: E402

c = ac.get()
fr, rd = sys.argv[1], sys.argv[2]
for fn in sorted(os.listdir(fr)):
    if not fn.endswith('.jsonl'):
        continue
    rows = list(csv.DictReader(open(os.path.join(rd, fn.replace('.jsonl', '.csv')))))
    frames = [json.loads(line)['params'] for line in open(os.path.join(fr, fn))]
    errs = []
    for i, row in enumerate(rows):
        k = min(len(frames) - 1, int(i / 30 * 20))
        p = frames[k]
        table = float(np.interp(p['HipsY'], c.hips_y_value, c.hips_y))
        pred = table - (c.hip_table_mid - float(np.array(c._hip_features(p)) @ c.hip_w))
        errs.append(pred - float(row['avatarHips']))
    e = np.array(errs)
    print(f"{fn[:-6]:14s} model minus actual: mean {e.mean():+.3f} std {e.std():.3f} min {e.min():+.3f} max {e.max():+.3f}")
