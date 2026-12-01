# SPDX-License-Identifier: AGPL-3.0-only
# 给 Gabriel 的 motion_server/retarget_core.py 加两件事，可重复运行，总是从 .orig 改：
# 1. 手臂方向相对胸口（默认），RETARGET_ARM_FRAME=pelvis 退回原样。手臂休息角是换参考系后从 8 段站立现量的。
# 2. 有查表（arm_calib.py）就用表覆盖手臂四个参数，RETARGET_ARM_CALIB=0 关掉。
# 用法：python patch_arm_frame.py [motion_server 目录]
import os
import shutil
import sys

MS = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('MOTION_SERVER_DIR') or os.path.join(
    os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body')), 'gabriel', 'motion_server')
p = os.path.join(MS, 'retarget_core.py')
if not os.path.exists(p + '.orig'):
    shutil.copy2(p, p + '.orig')
s = open(p + '.orig', encoding='utf8').read()


def swap(a, b):
    global s
    if s.count(a) != 1:
        raise SystemExit(f'anchor {s.count(a)}: {a[:60]}')
    s = s.replace(a, b)


swap("HIPS, SPINE, SPINE1, SPINE2, SPINE3, NECK, HEAD = range(7)\n",
     "import os\nimport arm_calib\nARM_FRAME = os.environ.get('RETARGET_ARM_FRAME', 'chest')\n\nHIPS, SPINE, SPINE1, SPINE2, SPINE3, NECK, HEAD = range(7)\n")
swap("# measured stand pose: hips height and lowest joint above the y=0 floor\n",
     "if ARM_FRAME == 'chest':\n    # arm rest angles re-measured relative to the chest, mean of 8 stand clips\n    CORE_REST.update({'LArmFB': 0.043, 'LArmTW': 0.697, 'LArmUp': 0.265, 'RArmFB': 0.005, 'RArmTW': -0.643, 'RArmUp': 0.268})\n\n# measured stand pose: hips height and lowest joint above the y=0 floor\n")
swap("    for side, sh, el, wr, he, lat in (\n",
     "    # unity arm muscles act relative to the chest. measuring off the pelvis counts the spine bend twice.\n    RA = R[SPINE3].T if ARM_FRAME == 'chest' else R0T\n\n    for side, sh, el, wr, he, lat in (\n")
swap("        u = R0T @ _norm(joints[el] - joints[sh])   # upper arm dir, body frame\n", "        u = RA @ _norm(joints[el] - joints[sh])   # upper arm dir, body frame\n")
swap("        f = R0T @ _norm(joints[wr] - joints[el])   # forearm dir\n", "        f = RA @ _norm(joints[wr] - joints[el])   # forearm dir\n")
s = s.rstrip('\n') + """


_frame_to_params = CoreRetargeter.frame_to_params


_calib_failed = False


def _frame_to_params_calibrated(self, joints, rotmats, heading, root_pos, smooth_root):
    global _calib_failed
    out = _frame_to_params(self, joints, rotmats, heading, root_pos, smooth_root)
    calib = arm_calib.get()
    if calib is None:
        return out
    fallback = dict(out)
    try:
        calib.apply(self, out, joints, rotmats)
    except Exception as e:  # 表出问题也别把动作停了，退回上游的结果，只报一次
        if not _calib_failed:
            print(f'arm_calib failed, using upstream values: {e!r}', flush=True)
            _calib_failed = True
        return fallback
    return out


CoreRetargeter.frame_to_params = _frame_to_params_calibrated
_reset_root = CoreRetargeter.reset_root
_core_init = CoreRetargeter.__init__


def _reset_root_calibrated(self):
    _reset_root(self)
    self.__dict__.pop('_arm_state', None)


def _init_calibrated(self, *args, **kwargs):
    _core_init(self, *args, **kwargs)
    arm_calib.get()  # 启动时就加载，表坏了当场报，不要等到第一帧


CoreRetargeter.reset_root = _reset_root_calibrated
CoreRetargeter.__init__ = _init_calibrated
"""
open(p, 'w', encoding='utf8').write(s)
print('patched')
