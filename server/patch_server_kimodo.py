# SPDX-License-Identifier: AGPL-3.0-only
# 给 Gabriel 的 motion_server/server.py 加 --model kimodo：引擎换成 KimodoEngine（30 fps），重定向照旧用 CoreRetargeter。
# hello 里的 backend 仍报 ardy：客户端的手势和寻路按这个名字开关，Kimodo 输出的也是 Core-27。可重复运行。
# 用法：python patch_server_kimodo.py [motion_server 目录]
import os
import sys

MS = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('MOTION_SERVER_DIR') or os.path.join(
    os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body')), 'gabriel', 'motion_server')
p = os.path.join(MS, 'server.py')
s = open(p, encoding='utf8').read()
if 'KimodoEngine' in s:
    print('already patched')
    raise SystemExit


def swap(a, b):
    global s
    if s.count(a) != 1:
        raise SystemExit(f'anchor {s.count(a)}: {a[:60]}')
    s = s.replace(a, b)


swap("ARDY_MODELS = ('core8',)\n", "ARDY_MODELS = ('core8',)\nKIMODO_MODELS = ('kimodo',)\n")
swap("""    if args.model in ARDY_MODELS:
        from ardy_engine import ArdyEngine
        from retarget_core import CoreRetargeter
        engine = ArdyEngine(model=args.model, steps=args.steps, hist_cap_s=args.history)
""", """    if args.model in ARDY_MODELS + KIMODO_MODELS:
        from retarget_core import CoreRetargeter
        if args.model in KIMODO_MODELS:
            from kimodo_engine import KimodoEngine
            engine = KimodoEngine(model=args.model, steps=args.steps, hist_cap_s=args.history)
        else:
            from ardy_engine import ArdyEngine
            engine = ArdyEngine(model=args.model, steps=args.steps, hist_cap_s=args.history)
""")
swap("choices=list(DART_MODELS + ARDY_MODELS)", "choices=list(DART_MODELS + ARDY_MODELS + KIMODO_MODELS)")
swap("backend = 'ardy' if args.model in ARDY_MODELS else 'dart'", "backend = 'ardy' if args.model in ARDY_MODELS + KIMODO_MODELS else 'dart'")
open(p, 'w', encoding='utf8').write(s)
print('patched')
