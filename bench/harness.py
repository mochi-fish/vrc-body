# SPDX-License-Identifier: AGPL-3.0-only
# 跑分的公共部分：登记用例、攒结果、打表、跟基线比。用例在 cases_*.py，入口是 run.py。
import json
import os
import platform
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = 'mochi-bench/1'
REL_MARGIN = 0.30  # 速度慢出基线这么多才算变慢，还要超过各用例自己的 noise

GROUPS = []  # (这一组会给出的 id, 函数)
NOISE = {}   # id -> 绝对差在这以内不算变慢


def group(*ids):
    """登记一组一起跑的用例：一次真跑往往能量出好几个数。函数收 ctx，返回结果列表。"""
    def add(fn):
        GROUPS.append((ids, fn))
        return fn
    return add


class Ctx:
    def __init__(self, mode, tmp):
        self.mode, self.tmp = mode, tmp

    def pick(self, smoke, default, full):
        return {'smoke': smoke, 'default': default, 'full': full}[self.mode]


def speed(id_, title, unit, samples=None, value=None, n=None, better='lower', noise=0.0, **params):
    """noise 是绝对噪声线，单位和这一项一样。"""
    NOISE[id_] = noise
    r = {'id': id_, 'title': title, 'kind': 'speed', 'unit': unit, 'better': better}
    if samples is not None:
        if not len(samples):
            raise RuntimeError(f'{id_}：一个样本都没量到')
        r.update(n=len(samples), p50=_r(np.percentile(samples, 50)), p95=_r(np.percentile(samples, 95)), min=_r(min(samples)))
    else:
        r.update(value=_r(value), n=n)
    r['params'] = params
    return r


def quality(id_, title, unit, value, n, floor, better='higher', **params):
    """floor 是及格线：better 是 higher 时不能低于它，是 lower 时不能高于它。只留两位小数：质量一变差就报，不能让换个 CPU 的末位误差也算。"""
    return {'id': id_, 'title': title, 'kind': 'quality', 'unit': unit, 'better': better, 'value': round(float(value), 2), 'n': n, 'floor': floor, 'params': params}


def rules(id_, title, checks, **params):
    """一串 (说法, 对不对) 合成一个百分数，不对的打到 stderr。"""
    for name, good in checks:
        if not good:
            print(f'  没过：{id_}：{name}', file=sys.stderr, flush=True)
    return quality(id_, title, '%', 100.0 * sum(bool(g) for _, g in checks) / len(checks), len(checks), 100, **params)


def _r(v):
    return round(float(v), 3)


def _git(*args):
    return subprocess.run(['git', '-C', ROOT, *args], capture_output=True, text=True, encoding='utf-8').stdout.strip()


def _cpu():
    try:
        with open('/proc/cpuinfo', encoding='utf-8') as f:
            return next(line.split(':', 1)[1].strip() for line in f if line.startswith('model name'))
    except (OSError, StopIteration):
        return platform.processor() or platform.machine()


def report(mode, results):
    return {
        'schema': SCHEMA, 'repo': 'vrc-body', 'commit': _git('rev-parse', 'HEAD'), 'dirty': bool(_git('status', '--porcelain')),
        'date': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'env': {'runtime': f'python {platform.python_version()}', 'cpu': _cpu(), 'cores': os.cpu_count(),
                'os': f'{platform.system()} {platform.release()} {platform.machine()}'},
        'mode': mode, 'results': results,
    }


# ---- 打表 ----
def _width(s):
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)


def _pad(s, w, right=False):
    gap = ' ' * max(0, w - _width(s))
    return gap + s if right else s + gap


def _num(v):
    return '' if v is None else f'{v:.3g}' if abs(v) < 100 else f'{v:.0f}'


def _params(r):
    return ' '.join(f'{k}={v}' for k, v in r['params'].items())


def below_floor(r):
    if r['kind'] != 'quality':
        return False
    return r['value'] < r['floor'] if r['better'] == 'higher' else r['value'] > r['floor']


def table(results):
    head = ('项目', '数值', 'p95', '最小', '单位', '次数', '及格线', '说明')
    rows = []
    for r in results:
        floor = '' if r['kind'] == 'speed' else ('≥' if r['better'] == 'higher' else '≤') + _num(r['floor']) + ('  没过' if below_floor(r) else '')
        rows.append((r['id'], _num(r.get('p50', r.get('value'))), _num(r.get('p95')), _num(r.get('min')), r['unit'], str(r['n'] or ''), floor,
                     r['title'] + (f'（{_params(r)}）' if r['params'] else '')))
    widths = [max(_width(row[i]) for row in [head, *rows]) for i in range(len(head) - 1)]
    lines = []
    for row in [head, *rows]:
        lines.append('  '.join([*(_pad(c, w, right=i in (1, 2, 3, 5)) for i, (c, w) in enumerate(zip(row, widths))), row[-1]]).rstrip())
    return '\n'.join(lines)


# ---- 比较 ----
def key(r):
    return r['id'], json.dumps(r['params'], sort_keys=True, ensure_ascii=False)


def _best_too(r, b):
    """最快的那次是不是也慢了。机器忙的时候中位数能翻一倍，最快的那次几乎不动。最快的那次比噪声线还小时看不出什么，只看中位数；越大越好的也只看中位数。"""
    return r['better'] == 'higher' or b.get('min', 0.0) <= NOISE.get(r['id'], 0.0) or r['min'] - b['min'] > REL_MARGIN * b['min']


def compare(now, base):
    """返回 (要打印的行, 质量变差的条数, 速度变慢的条数)。按 id 和 params 对，速度比中位数和最快的一次；机器不一样时速度只列出来，不算变慢。"""
    lines, bad_quality, bad_speed = [], 0, 0
    same_env = now['env'] == base['env']
    if not same_env:
        diff = '；'.join(f'{k}：{base["env"].get(k)} → {v}' for k, v in now['env'].items() if base['env'].get(k) != v)
        lines.append(f'注意：和基线不是同一个环境（{diff}）。速度只供参考，不判快慢。')
    if now['mode'] != base['mode']:
        lines.append(f'注意：基线是 {base["mode"]} 那一档跑的，这次是 {now["mode"]}，量不一样的项对不上。')
    old = {key(r): r for r in base['results']}
    matched = 0
    for r in now['results']:
        b = old.get(key(r))
        if b is None:
            continue
        matched += 1
        a, was = r.get('p50', r.get('value')), b.get('p50', b.get('value'))
        worse = a - was if r['better'] == 'lower' else was - a
        mark = ''
        if r['kind'] == 'quality':
            if worse > 0:
                bad_quality += 1
                mark = '质量变差'
        elif worse > NOISE.get(r['id'], 0.0) and worse > REL_MARGIN * abs(was) and _best_too(r, b):
            mark = '变慢' if same_env else '变慢（环境不同，仅供参考）'
            bad_speed += same_env
        pct = f'{(a - was) / abs(was) * 100:+.0f}%' if was else ''
        lines.append(f'{r["id"]:24s}{_num(was):>7s} → {_num(a):<7s}{_pad(r["unit"], 4)}{pct:>6s}  {mark}{"  " if mark else ""}{_params(r)}'.rstrip())
    lines.append(f'对上 {matched} 项；这次有、基线没有 {len(now["results"]) - matched} 项；基线有、这次没跑 {len(old) - matched} 项。')
    return lines, bad_quality, bad_speed
