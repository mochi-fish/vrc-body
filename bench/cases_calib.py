# SPDX-License-Identifier: AGPL-3.0-only
# server/arm_calib.py：一帧要算多久、解出来的动作像不像。表和动作都是 synth.py 用公式算的，
# 摆出来的样子由 synth.Avatar 直接用公式算，不查表。上游 retarget_core 不在本仓，它那一段的时间和误差这里量不到。
import contextlib
import functools
import json
import math
import os
import sys
import time

import numpy as np

import arm_calib
import synth
from harness import ROOT, group, quality, speed

FREE = ('idle', 'walk', 'hello', 'reach', 'squat', 'twist')  # 手不挨着身体，方向该照抄
JUMP = 0.25  # 相邻两帧参数差这么多就是跳了一下，和 unity/jumps.mjs 的缺省一样


def load(path):
    with open(os.path.join(os.path.dirname(path), 'rest_pose.json'), encoding='utf-8') as f, contextlib.redirect_stdout(sys.stderr):
        return arm_calib.ArmCalib(path, json.load(f))


@functools.cache
def synthetic(folder):
    avatar = synth.Avatar()
    return avatar, load(synth.calib_table(avatar, folder))


def solve(calib, m):
    """一段动作逐帧走 ArmCalib.apply。返回 (每帧参数, 每帧毫秒)。"""
    class Retargeter:  # 上游的那个对象，这里只拿来存上一帧的状态
        pass
    keep, outs, ms = Retargeter(), [], []
    for j, r, yaw in zip(m['joints'], m['rotmats'], m['yaw']):
        out = dict.fromkeys(synth.NAMES, 0.0)
        pitch, roll = arm_calib._pitch_roll(r[0], -yaw)  # 胯的朝向是上游解的，照它的写法填上
        out.update(_yaw=-yaw, HipsPitch=pitch / math.pi, HipsRoll=roll / math.pi)
        t = time.perf_counter()
        calib.apply(keep, out, j, r)
        ms.append((time.perf_counter() - t) * 1000)
        outs.append(out)
    return outs, ms


def shown(avatar, out):
    """这些参数在合成 avatar 上摆出来的样子。"""
    hips = synth.ry(-out['_yaw']) @ synth.rx(out['HipsPitch'] * math.pi) @ synth.rz(out['HipsRoll'] * math.pi)
    return avatar.pose(out, synth.unity(hips))


def deg(a, b):
    return math.degrees(arm_calib._angle(synth.FLIP @ synth.norm(a), b))


def turn(raw, got):
    return math.degrees(arm_calib._axis_angle(got @ synth.unity(raw).T)[1])


def into_head(pose, side='R'):
    """上臂、前臂、手离头的表面多远，米；负的是插进去了。"""
    at = pose[side + 'armat']
    points = [a + (b - a) * k for a, b in zip(at, at[1:]) for k in np.linspace(0, 1, 6)]
    return min(float(np.linalg.norm(q - c)) - r for q in points for c, r in pose['balls'])


@group('calib.frame', 'calib.direction', 'calib.lean_back', 'calib.foot_height', 'calib.clap_gap', 'calib.touch_head', 'calib.in_head', 'calib.jumps')
def retarget(ctx):
    secs = ctx.pick(2, 6, 60)
    avatar, calib = synthetic(ctx.tmp)
    clips = {name: synth.record(name, secs) for name in synth.CLIPS}
    solve(calib, {k: v[:30] for k, v in clips['idle'].items()})  # 热身
    ms, err = [], {'arm': [], 'leg': [], 'foot': [], 'torso': []}
    lean, sole, clap, touch, inside = [], [], [], [], []
    jumps = frames = 0
    for name, m in clips.items():
        outs, took = solve(calib, m)
        ms += took
        frames += len(outs)
        jumps += sum(abs(b[k] - a[k]) > JUMP for a, b in zip(outs, outs[1:]) for k in synth.NAMES)
        for j, r, out in zip(m['joints'], m['rotmats'], outs):
            pose = shown(avatar, out)
            if name == 'lounge':
                lean.append(turn(r[4], pose['chest']))
                continue  # 胯故意改过了，腿跟着变，不和别的混着算
            err['torso'] += [turn(r[4], pose['chest']), turn(r[6], pose['head'])]
            for s, hip, knee, ankle, toe in arm_calib.LEGS:
                thigh, shin, foot = pose[s + 'leg']
                err['leg'] += [deg(j[knee] - j[hip], thigh), deg(j[ankle] - j[knee], shin)]
                err['foot'].append(deg(j[toe] - j[ankle], foot))
            # 这几段动作总有一只脚踩着地
            low = min(float(pose[s + 'legat'][k][1]) for s in 'LR' for k in (2, 3))
            sole.append(abs(pose['hips_y'] + low - avatar.lowest) * 100)
            if name in FREE:
                for s, sh, el, wr, he in arm_calib.ARMS:
                    err['arm'] += [deg(j[b] - j[a], d) for a, b, d in zip((sh, el, wr), (el, wr, he), pose[s + 'arm'])]
            elif name == 'clap':
                want = np.linalg.norm(j[16] - j[10]) * (avatar.upper + avatar.fore) / sum(synth.RAW_ARM)
                clap.append(abs(np.linalg.norm(pose['Larmat'][2] - pose['Rarmat'][2]) - want) * 100)
        if name == 'pat_head':
            for j, r, out in list(zip(m['joints'], m['rotmats'], outs))[int(1.5 * synth.FPS):]:  # 前 1.5 秒手还在路上
                pose = shown(avatar, out)
                raw = np.linalg.norm(j[10] - (j[6] + r[6] @ np.array([0.0, 0.08, 0.02]))) - arm_calib.RAW_HEAD_RADIUS
                got = min(np.linalg.norm(pose['Rarmat'][2] - c) - rad for c, rad in pose['balls'])
                touch.append(abs(got - raw) * 100)
                inside.append(max(0.0, -into_head(pose)) * 100)
    p = {'table': 41, 'seconds': secs}
    out = [speed('calib.frame', '动作服务器每帧用标定表解一次（一帧的预算是 33 毫秒，还要分给生成）', 'ms', ms, noise=1.0, **p)]
    for part, title, floor in (('arm', '手臂和手', 3), ('leg', '大腿小腿', 4), ('foot', '脚掌', 14), ('torso', '胸口和头', 2)):
        out.append(quality('calib.direction', f'{title}的朝向和原动作差多少度（95% 的帧以内）', '度', np.percentile(err[part], 95), len(err[part]), floor, better='lower', part=part, **p))
    return out + [
        quality('calib.lean_back', '坐着往后仰时胸口歪多少度（最差一帧；太大看着像倒立）', '度', max(lean), len(lean), 8, better='lower', **p),
        quality('calib.foot_height', '踩着地的脚离地面差几厘米（95% 的帧以内）', 'cm', np.percentile(sole, 95), len(sole), 2, better='lower', **p),
        quality('calib.clap_gap', '拍手时两手的距离差几厘米（平均）', 'cm', np.mean(clap), len(clap), 1.5, better='lower', **p),
        quality('calib.touch_head', '摸头时手离头的距离差几厘米（平均）', 'cm', np.mean(touch), len(touch), 3, better='lower', **p),
        quality('calib.in_head', '摸头时手插进头里几厘米（最深一帧）', 'cm', max(inside), len(inside), 1, better='lower', **p),
        quality('calib.jumps', '动作是连着的，参数却一帧跳一大截的次数', '次', jumps, frames, 0, better='lower', **p),
    ]


@group('calib.solver')
def solver(ctx):
    """只看反解这一步，用 tools/solver_residual.py 的算法。仓里带的示例表只有 9 格，也一起看。"""
    os.environ['MOTION_SERVER_DIR'] = os.path.join(ROOT, 'server')  # 它 import 时要找 arm_calib，指到本仓的
    from solver_residual import residual
    secs = ctx.pick(2, 6, 60)
    m = synth.record('reach', secs)
    out = []
    for table, calib in ((9, load(os.path.join(ROOT, 'calib', 'example', 'arm_calib.json'))), (41, synthetic(ctx.tmp)[1])):
        res, _ = residual(calib, m)
        all_ = np.concatenate(list(res.values()))
        out.append(quality('calib.solver', '伸手时手臂反解差多少度（95% 的帧以内）', '度', np.percentile(all_, 95), len(all_), 1, better='lower', table=table, seconds=secs))
    return out
