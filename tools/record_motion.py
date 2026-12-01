# SPDX-License-Identifier: AGPL-3.0-only
# 录一批 ARDY 动作（完整数据：关节、旋转、朝向、根），存 npz。之后换重定向算法不用重新生成，A/B 比的是同一段动作。
# 用法：record_motion.py <输出目录> [步数] [m1|m2]。m2 是压力测试：大幅度、容易翻到另一解的动作。
import os
import sys
import time

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
os.environ.setdefault('HF_HOME', os.path.join(R, 'hf'))
sys.path.insert(0, MS)

import numpy as np  # noqa: E402

from ardy_engine import ArdyEngine  # noqa: E402

out = sys.argv[1]
steps = int(sys.argv[2]) if len(sys.argv) > 2 else 10
which = sys.argv[3] if len(sys.argv) > 3 else 'm1'
os.makedirs(out, exist_ok=True)
SETS = {
    'm1': [
        ('00-stand', 'a person stands still'),
        ('01-wave', 'a person waves hello with the right hand'),
        ('02-walk-turn', 'a person walks forward and then turns around'),
        ('03-sit', 'a person sits down on the ground'),
        ('04-jump', 'a person jumps happily'),
        ('05-clap', 'a person claps their hands'),
        ('06-dance', 'a person dances happily'),
        ('07-bow', 'a person bows'),
        ('08-point', 'a person points at something in front of them with the right hand'),
    ],
    'm2': [
        ('11-lie', 'a person lies down on the floor'),
        ('12-kneel', 'a person kneels on one knee'),
        ('13-crawl', 'a person crawls on hands and knees'),
        ('14-cartwheel', 'a person does a cartwheel'),
        ('15-spin', 'a person spins around quickly'),
        ('16-kick', 'a person kicks with the right leg'),
        ('17-stretch', 'a person stretches both arms above their head'),
        ('18-cross', 'a person crosses their arms over their chest'),
    ],
}
e = ArdyEngine(model='core8', steps=steps)
KEYS = ['joints', 'rotmats', 'heading', 'root_pos', 'smooth_root']
for name, prompt in SETS[which]:
    t0 = time.perf_counter()
    e.reset()
    e.set_prompt('a person stands still')
    for _ in range(80):
        e.next_frame()
    e.set_prompt(prompt)
    frames = [e.next_frame() for _ in range(180)]
    np.savez(os.path.join(out, name + '.npz'), prompt=prompt, **{k: np.stack([np.asarray(f[k]) for f in frames]) for k in KEYS})
    print(name, 'frames', len(frames), 'seconds', round(time.perf_counter() - t0, 1), flush=True)
print('record-done', flush=True)
os._exit(0)
