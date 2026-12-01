# SPDX-License-Identifier: AGPL-3.0-only
# 用 KimodoEngine 录和 ARDY 那套一样的测试动作：先站 4 秒，再发提示录 9 秒，按 30 fps 实时取帧（和服务器一样，生成慢了就停在最后一帧）。
# 存成 replay.py 读的 npz，带 fps。也顺带记每次换提示后多久身体开始动。
# 用法：record_kimodo.py <输出目录> <m1|m2|stand>
import os
import sys
import time

R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
MS = os.environ.get('MOTION_SERVER_DIR') or os.path.join(R, 'gabriel', 'motion_server')
sys.path.insert(0, MS)
import numpy as np  # noqa: E402

from kimodo_engine import KimodoEngine  # noqa: E402

out, which = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
SETS = {
    'm1': [('01-wave', 'a person waves hello with the right hand'), ('02-walk-turn', 'a person walks forward and then turns around'),
           ('03-sit', 'a person sits down on the ground'), ('04-jump', 'a person jumps happily'), ('05-clap', 'a person claps their hands'),
           ('06-dance', 'a person dances happily'), ('07-bow', 'a person bows'),
           ('08-point', 'a person points at something in front of them with the right hand')],
    'm2': [('11-lie', 'a person lies down on the floor'), ('12-kneel', 'a person kneels on one knee'), ('13-crawl', 'a person crawls on hands and knees'),
           ('14-cartwheel', 'a person does a cartwheel'), ('15-spin', 'a person spins around quickly'), ('16-kick', 'a person kicks with the right leg'),
           ('17-stretch', 'a person stretches both arms above their head'), ('18-cross', 'a person crosses their arms over their chest')],
    'stand': [(f'stand-{i}', 'a person stands still') for i in range(4)],
}
KEYS = ['joints', 'rotmats', 'heading', 'root_pos', 'smooth_root']
e = KimodoEngine()
fps = e.fps


def pull(n):
    frames = []
    t = time.perf_counter()
    for i in range(n):
        frames.append(e.next_frame())
        t += 1.0 / fps
        d = t - time.perf_counter()
        if d > 0:
            time.sleep(d)
    return frames


for name, prompt in SETS[which]:
    e.reset()
    s0 = e.stalls
    pull(4 * fps)
    e.set_prompt(prompt)
    frames = pull(9 * fps)
    # 身体从第几帧开始离开站姿：手、脚相对胯部移动超过 5 厘米
    ref = frames[0]['joints'] - frames[0]['joints'][0]
    moved = next((i for i, f in enumerate(frames) if np.abs((f['joints'] - f['joints'][0]) - ref).max() > 0.05), None)
    np.savez(os.path.join(out, name + '.npz'), prompt=prompt, fps=fps, **{k: np.stack([np.asarray(f[k]) for f in frames]) for k in KEYS})
    print(name, 'frames', len(frames), 'stalls', e.stalls - s0, 'moves after', None if moved is None else round(moved / fps, 2), 's',
          'gen', [g[3] for g in list(e.gen_log)[-3:]], flush=True)
print('record-done', flush=True)
os._exit(0)
