# SPDX-License-Identifier: AGPL-3.0-only
# 跑分入口。每一项量什么、怎么比，见 bench/README.md。
# 用法：python bench/run.py [--smoke | --full] [--only <id 前缀>] [--json <文件>] [--compare <基线.json>] [--write-baseline] [--strict-speed]
# 只跟本机的假服务器说话，OSC 发到随机空闲端口；9000、9001 一律不用（live.py 里挡住了）。
import os
import sys

sys.dont_write_bytecode = True
# 量的是出厂设置：调用者环境里的开关不算数。要在 import 之前清，arm_calib 和 kimodo_engine 一 import 就读
for name in list(os.environ):
    if name.startswith(('RETARGET_', 'KIMODO_', 'VRC_BODY_')):
        del os.environ[name]

import argparse  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import traceback  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE), os.path.join(os.path.dirname(HERE), 'server'), os.path.join(os.path.dirname(HERE), 'tools')]
BASELINE = os.path.join(HERE, 'baseline.json')


def main():
    ap = argparse.ArgumentParser(description='vrc-body 的跑分')
    size = ap.add_mutually_exclusive_group()
    size.add_argument('--smoke', action='store_true', help='最小的量，十几秒，只看每一项都跑得起来、过得了及格线')
    size.add_argument('--full', action='store_true', help='量大一些，几分钟')
    ap.add_argument('--list', action='store_true', help='只列出有哪些 id')
    ap.add_argument('--only', default='', metavar='前缀', help='只跑 id 以它开头的')
    ap.add_argument('--json', metavar='文件', help='把结果写成 JSON')
    ap.add_argument('--compare', metavar='基线', help='跟这份结果比')
    ap.add_argument('--write-baseline', action='store_true', help='把结果写成 bench/baseline.json')
    ap.add_argument('--strict-speed', action='store_true', help='比出速度变慢时也算失败')
    args = ap.parse_args()
    if args.write_baseline and (args.only or args.smoke):
        ap.error('--write-baseline 要正经跑全部，不能和 --only、--smoke 一起用')
    base = None
    if args.compare:  # 先读：文件不对就别白跑
        with open(args.compare, encoding='utf-8') as f:
            base = json.load(f)

    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8')  # Windows 的控制台缺省不是 utf-8
    # 被测的代码会认主目录，一律指到临时目录
    tmp = tempfile.mkdtemp(prefix='vrc-body-bench-')
    os.environ.update(HOME=tmp, USERPROFILE=tmp, VRC_BODY_WSL_HOME=tmp)
    try:
        import harness
        import cases_body  # noqa: F401
        import cases_clock  # noqa: F401
        import cases_calib  # noqa: F401
        import cases_engine  # noqa: F401
        if args.list:
            print('\n'.join(i for ids, _ in harness.GROUPS for i in ids))
            return 0
        mode = 'smoke' if args.smoke else 'full' if args.full else 'default'
        ctx = harness.Ctx(mode, tmp)
        results, broken = [], []
        for ids, fn in harness.GROUPS:
            if not any(i.startswith(args.only) for i in ids):
                continue
            print(f'… {" ".join(ids)}', file=sys.stderr, flush=True)
            try:
                results += [r for r in fn(ctx) if r['id'].startswith(args.only)]
            except Exception:
                traceback.print_exc()
                broken += ids
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not results and not broken:
        ap.error(f'没有 id 以 {args.only} 开头的用例')

    rep = harness.report(mode, results)
    print(harness.table(results))
    failed = bool(broken)
    if broken:
        print(f'\n没跑成：{" ".join(broken)}')
    low = [r['id'] for r in results if harness.below_floor(r)]
    if low:
        failed = True
        print(f'\n没到及格线：{" ".join(low)}')
    if base is not None:
        lines, bad_quality, bad_speed = harness.compare(rep, base)
        print('\n跟基线比（' + f'{base["commit"][:7]}，{base["date"]}' + '）')
        print('\n'.join(lines))
        failed = failed or bad_quality > 0 or (args.strict_speed and bad_speed > 0)
    paths = [args.json] if args.json else []
    if args.write_baseline and not failed:
        paths.append(BASELINE)
    for path in paths:
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
            f.write('\n')
    if args.write_baseline:
        print('\n有没过的，没写基线' if failed else f'\n写好了 {BASELINE}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
