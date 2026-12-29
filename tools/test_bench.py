# SPDX-License-Identifier: AGPL-3.0-only
# bench/ 跑得起来吗：用最小的量把每一项都跑一遍，看输出的格式对不对、质量那几项过没过及格线、比较判得对不对。快慢一律不管。
# 要 requirements.txt 和 numpy。OSC 只发到随机空闲端口。用法：python -B tools/test_bench.py
import copy
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, 'bench', 'run.py')
sys.path[:0] = [os.path.join(ROOT, 'bench')]
import run  # noqa: E402, F401  import 它就把 bench/ 要的路径都配好了
import harness  # noqa: E402
import cases_body, cases_calib, cases_clock, cases_engine  # noqa: E402, E401, F401  登记各自的用例

fails = 0


def ok(cond, msg):
    global fails
    print(('PASS ' if cond else 'FAIL ') + msg, flush=True)
    if not cond:
        fails += 1


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def well_formed(r):
    both = isinstance(r['title'], str) and isinstance(r['unit'], str) and isinstance(r['params'], dict) and r['better'] in ('lower', 'higher') and number(r['n'])
    if r['kind'] == 'quality':
        return both and number(r['value']) and number(r['floor'])
    return both and r['kind'] == 'speed' and (number(r.get('value')) or all(number(r.get(k)) for k in ('p50', 'p95', 'min')))


with tempfile.TemporaryDirectory() as tmp:
    out = os.path.join(tmp, 'smoke.json')
    p = subprocess.run([sys.executable, '-B', RUN, '--smoke', '--json', out], capture_output=True, text=True, encoding='utf-8', timeout=300)
    print(p.stdout)
    if p.returncode:
        print(p.stderr)
    ok(p.returncode == 0, 'a) --smoke 每一项都跑得起来，质量过及格线')
    with open(out, encoding='utf-8') as f:
        rep = json.load(f)
    ok(set(rep) == {'schema', 'repo', 'commit', 'dirty', 'date', 'env', 'mode', 'results'} and rep['schema'] == 'mochi-bench/1' and rep['repo'] == 'vrc-body'
       and rep['mode'] == 'smoke' and set(rep['env']) == {'runtime', 'cpu', 'cores', 'os'}, 'b) 外层的格式')
    bad = [r['id'] for r in rep['results'] if not well_formed(r)]
    ok(not bad, f'c) 每一项的格式（不对的：{bad}）')
    keys = [harness.key(r) for r in rep['results']]
    ok(len(set(keys)) == len(keys), 'd) id 加 params 不重复，跟基线对得上号')
    declared = [i for ids, _ in harness.GROUPS for i in ids]
    # 读不到进程 CPU 的系统上（macOS）没有那两项
    missing = set(declared) - {r['id'] for r in rep['results']} - (set() if sys.platform in ('linux', 'win32') else {'body.cpu_moving', 'body.cpu_free'})
    ok(declared and not missing, f'e) 登记过的 id 都有结果（缺：{sorted(missing)}）')

    # 拿这次的结果改一改当基线，看判得对不对
    worse = copy.deepcopy(rep)
    for r in worse['results']:
        if r['id'] == 'mute.rules':
            r['value'] = 101  # 基线比现在好
    base = os.path.join(tmp, 'base.json')
    with open(base, 'w', encoding='utf-8') as f:
        json.dump(worse, f)
    p = subprocess.run([sys.executable, '-B', RUN, '--smoke', '--only', 'mute', '--compare', base], capture_output=True, text=True, encoding='utf-8', timeout=60)
    ok(p.returncode == 1 and '质量变差' in p.stdout, 'f) 质量比基线差：报出来，退出码 1')
    p = subprocess.run([sys.executable, '-B', RUN, '--compare', os.path.join(tmp, 'nothing.json')], capture_output=True, text=True, encoding='utf-8', timeout=60)
    ok(p.returncode == 2, 'g) 基线文件不在：马上说，退出码 2，不白跑')

harness.NOISE.update(fast=1.0, slow=1.0)


def fake(cpu, best=None, **values):
    return {'schema': harness.SCHEMA, 'mode': 'default', 'env': {'cpu': cpu}, 'results': [
        {'id': k, 'kind': 'speed', 'unit': 'ms', 'better': 'lower', 'n': 9, 'p50': v, 'p95': v, 'min': best or v, 'params': {}} for k, v in values.items()]}


ok(harness.compare(fake('a', fast=1.5, slow=20), fake('a', fast=0.6, slow=10))[1:] == (0, 1), 'h) 速度：差得多但没过噪声线的不算，两样都过了才算变慢')
ok(harness.compare(fake('a', slow=12), fake('a', slow=10))[1:] == (0, 0), 'i) 速度：慢 20% 不算')
ok(harness.compare(fake('a', best=8, slow=20), fake('a', best=8, slow=10))[1:] == (0, 0), 'j) 速度：中位数慢了、最快的一次没慢，是机器在忙，不算')
lines, *n = harness.compare(fake('b', slow=20), fake('a', slow=10))
ok(n == [0, 0] and '不是同一个环境' in lines[0], 'k) 换了机器：提醒一句，速度不判')
print(f'done, {fails} failed')
sys.exit(1 if fails else 0)
