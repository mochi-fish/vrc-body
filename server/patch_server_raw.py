# SPDX-License-Identifier: AGPL-3.0-only
# 让 Gabriel 动作服务器的原始数据里带上骨头旋转（RAW_ROTS=1 时），好把线上出事的动作录下来离线重放。可重复运行。
# 用法（跑动作服务器的那台机器上）：python patch_server_raw.py [motion_server 目录]
import os
import sys

MS = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('MOTION_SERVER_DIR') or os.path.join(
    os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body')), 'gabriel', 'motion_server')
p = os.path.join(MS, 'server.py')
s = open(p, encoding='utf8').read()
if 'RAW_ROTS' in s:
    print('already patched')
    raise SystemExit
old = """        def raw_of(f):
            return {'joints': f['joints'].reshape(-1).tolist()}
"""
new = """        def raw_of(f):
            out = {'joints': f['joints'].reshape(-1).tolist()}
            if os.environ.get('RAW_ROTS') == '1':
                out['rots'] = [round(float(v), 5) for v in f['rotmats'].reshape(-1)]
            return out
"""
if s.count(old) != 1:
    raise SystemExit('anchor not found')
s = s.replace(old, new)
if '\nimport os\n' not in s:
    s = s.replace('\nimport ', '\nimport os\nimport ', 1)
open(p, 'w', encoding='utf8').write(s)
print('patched')
