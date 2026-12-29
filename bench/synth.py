# SPDX-License-Identifier: AGPL-3.0-only
# 一具公式算出来的 avatar，和几段公式算出来的人体动作。都不来自真的 avatar 或录像。
# avatar 有两副面孔：calib_table() 像 Unity 那样把它一格一格摆出来，写成和真表一样大的标定表，给 server/arm_calib.py 读；
# Avatar.pose() 直接用公式算它摆出来的样子，拿来当真相。所以解得准不准，不是拿表自己验自己。
# 坐标和 arm_calib.py 一样：表是 Unity 的（左在 -x），动作是模型的（左在 +x），差一个 FLIP。
import json
import math
import os

import numpy as np

from arm_calib import FLIP, _norm as norm, _axis_rot

SX = {'L': -1.0, 'R': 1.0}  # Unity 里左右手在哪边
RAD = math.pi / 180
X, Y, Z = np.eye(3)


def rx(a):
    return _axis_rot(X, a)


def ry(a):
    return _axis_rot(Y, a)


def rz(a):
    return _axis_rot(Z, a)


def swing(*parts):
    """几个 (轴, 角度) 合成一次摆动，和 Unity 的肌肉一样是加在一起转，不是一个接一个转。"""
    w = sum(axis * a for axis, a in parts)
    n = float(np.linalg.norm(w))
    return _axis_rot(w / n, n) if n > 1e-9 else np.eye(3)


def muscle(v, lo, hi):
    """参数 -1..1 对应的角度，两头不对称。"""
    return RAD * (v * hi if v > 0 else -v * lo)


class Avatar:
    """头大、肩窄、手短、腿短的一具，和真人比例差得多：手拍手、摸头、脚踩地都要靠解，照抄不行。"""
    upper, fore, hand = 0.21, 0.19, 0.15
    thigh, shin, foot, hip_offset = 0.36, 0.38, 0.11, 0.08
    pivot = np.array([0.0, 0.20, 0.0])       # 头骨相对胸骨
    center = np.array([0.0, 0.09, 0.01])     # 头的中心相对头骨
    radii = np.array([0.13, 0.15, 0.14])
    spheres = np.array([[0, .09, .01, .13], [0, .15, -.01, .11], [0, .05, .04, .10], [0, .10, -.05, .11]])
    to_hips = np.array([0.0, -0.28, 0.0])    # 胯骨相对胸骨
    lowest = 0.02
    foot_dir = norm(np.array([0.0, -0.35, 0.94]))
    h0, c0 = rx(2 * RAD), rx(5 * RAD) @ rz(1 * RAD)  # 参数全 0 时胯、胸相对 T-pose 歪一点

    def arm(self, s, up, fb):
        r = swing((Z, SX[s] * muscle(up, -60, 100)), (Y, -SX[s] * muscle(fb, -100, 100)))
        d = norm(np.array([SX[s] * 0.72, -0.62, 0.30]))  # 参数全 0：手臂往下 40 度，偏前
        bend_to = _axis_rot(d, SX[s] * 0.2) @ norm(Z - float(Z @ d) * d)
        shoulder = np.array([SX[s] * (0.10 - 0.01 * up), 0.12 + 0.02 * up, 0.01 * fb])
        return r @ d, r @ bend_to, shoulder

    arm_gain = {'L': -1.9, 'R': 1.9}
    leg_gain = {'L': -0.9, 'R': 0.9}

    def leg(self, s, fb, io):
        a = 29 * RAD
        r = swing((X, muscle(fb, -90, 50)), (Z, SX[s] * muscle(io, -60, 60)))
        return r @ np.array([0.0, -math.cos(a), math.sin(a)]), r @ np.array([0.0, -math.sin(a), -math.cos(a)])

    def elbow(self, v):
        return (1 - v) / 2 * 150 * RAD

    def knee(self, v):
        return (1 - v) / 2 * 155 * RAD

    def ankle(self, v):
        return (75 + 45 * v) * RAD

    def wrist(self, s, ud, io):
        a, b = muscle(ud, -80, 80), muscle(io, -40, 40)
        return np.array([math.cos(a) * math.cos(b), SX[s] * math.sin(b), math.sin(a) * math.cos(b)])

    def spine(self, fb, lr, tw):
        return self.h0.T @ self.c0 @ swing((X, muscle(fb, -50, 60)), (Z, muscle(lr, -45, 45)), (Y, muscle(tw, -50, 50)))

    def head(self, nod, tilt, turn):
        return swing((X, muscle(nod, -50, 60)), (Z, muscle(tilt, -45, 45)), (Y, muscle(turn, -75, 75)))

    def pose(self, p, hips=None):
        """参数摆出来的样子。hips：胯在世界里的朝向，不给就是量表时的。返回世界里各骨头的方向、朝向、位置（相对胯）、胯高。"""
        hips = self.h0 if hips is None else hips
        chest = hips @ self.spine(p['SpineFB'], p['SpineLR'], p['SpineTW'])
        head = chest @ self.head(p['HeadNod'], p['HeadTilt'], p['HeadTurn'])
        out = {'hips': hips, 'chest': chest, 'head': head}
        chest_at = -(hips @ self.h0.T @ self.c0 @ self.to_hips)
        head_at = chest_at + chest @ self.pivot
        out['balls'] = [(head_at + head @ b[:3], b[3]) for b in self.spheres]
        # 重心：各段的质量乘中点。Unity 的 RootT 是重心，胯高 = 重心高 - 重心相对胯的高度
        mass = [(0.12, np.zeros(3)), (0.45, chest_at + chest @ np.array([0, 0.04, 0])), (0.08, head_at + head @ self.center)]
        arms, legs = chest @ self.c0.T, hips @ self.h0.T
        for s in 'LR':
            u, w, sh = self.arm(s, p[s + 'ArmUp'], p[s + 'ArmFB'])
            w = _axis_rot(u, p[s + 'ArmTW'] * self.arm_gain[s]) @ w
            b = self.elbow(p[s + 'Elbow'])
            f, n = math.cos(b) * u + math.sin(b) * w, np.cross(u, w)
            h = np.stack([f, n, np.cross(f, n)], axis=1) @ self.wrist(s, p[s + 'WristUD'], p[s + 'WristIO'])
            shoulder = chest_at + arms @ sh
            elbow = shoulder + self.upper * (arms @ u)
            wrist = elbow + self.fore * (arms @ f)
            tip = wrist + self.hand * (arms @ h)
            out[s + 'arm'] = (arms @ u, arms @ f, arms @ h)
            out[s + 'armat'] = (shoulder, elbow, wrist, tip)
            mass += [(0.03, (shoulder + elbow) / 2), (0.02, (elbow + wrist) / 2), (0.01, tip)]
            u, w = self.leg(s, p[s + 'LegFB'], p[s + 'LegIO'])
            w = _axis_rot(u, p[s + 'LegTW'] * self.leg_gain[s]) @ w
            b, a = self.knee(p[s + 'Knee']), self.ankle(p[s + 'FootUD'])
            k = math.cos(b) * u + math.sin(b) * w
            t = math.cos(a) * k + math.sin(a) * (math.sin(b) * u - math.cos(b) * w)  # 脚尖往膝盖弯的反方向翘
            root = hips @ np.array([SX[s] * 0.075, -0.028, 0.0])
            knee = root + self.thigh * (legs @ u)
            ankle = knee + self.shin * (legs @ k)
            toe = ankle + self.foot * (legs @ t)
            out[s + 'leg'] = (legs @ u, legs @ k, legs @ t)
            out[s + 'legat'] = (root, knee, ankle, toe)
            mass += [(0.10, (root + knee) / 2), (0.045, (knee + ankle) / 2), (0.015, (ankle + toe) / 2)]
        com = sum(m * at for m, at in mass) / sum(m for m, _ in mass)
        out['hips_y'] = 0.62 + 0.5 * p['HipsY'] - float(com[1])
        return out


NAMES = [s + n for s in 'LR' for n in ('ArmUp', 'ArmFB', 'ArmTW', 'Elbow', 'WristUD', 'WristIO', 'LegFB', 'LegIO', 'LegTW', 'Knee', 'FootUD')] + [
    'SpineFB', 'SpineLR', 'SpineTW', 'HeadNod', 'HeadTilt', 'HeadTurn', 'HipsY']
STAND = {'LLegFB': .58, 'RLegFB': .58, 'LKnee': .85, 'RKnee': .85, 'LArmUp': -.6, 'RArmUp': -.6, 'LArmFB': .1, 'RArmFB': .1, 'LElbow': 1.0, 'RElbow': 1.0}


def calib_table(av, folder):
    """按 unity/Runtime/MotionPreview.cs 的 CalibrateArms 的顺序和格数量一遍，写 arm_calib.json 和 rest_pose.json，返回前者的路径。"""
    def r(v):
        return np.round(np.asarray(v, float), 5).tolist()

    def six(m):
        return [*m[:, 0], *m[:, 1]]
    grid, wgrid, grid3 = (np.round(np.linspace(-1, 1, n), 4) for n in (41, 21, 11))
    bent = -0.3
    d = {'avatar': 'synthetic-bench', 'bentElbow': bent, 'h0': r(six(av.h0)), 'c0': r(six(av.c0)), 'grid': grid.tolist(), 'legs': {},
         'wrist': {'grid': wgrid.tolist()}}
    for s in 'LR':
        cells = [[av.arm(s, a, b) for b in grid] for a in grid]
        k = av.elbow(bent)
        d[s] = {'twistGain': av.arm_gain[s], 'bend': r([av.elbow(g) for g in grid]), 'u': r([[c[0] for c in row] for row in cells]),
                'f0': r([[math.cos(k) * c[0] + math.sin(k) * c[1] for c in row] for row in cells]), 's': r([[c[2] for c in row] for row in cells])}
        cells = [[av.leg(s, a, b) for b in grid] for a in grid]
        k = av.knee(0.0)
        d['legs'][s + 'foot'] = {'rest': r(math.acos(-av.foot_dir[1])), 'dir': r(av.foot_dir), 'angle': r([av.ankle(g) for g in grid])}
        d['legs'][s] = {'twistGain': av.leg_gain[s], 'bend': r([av.knee(g) for g in grid]), 'u': r([[c[0] for c in row] for row in cells]),
                        's0': r([[math.cos(k) * c[0] + math.sin(k) * c[1] for c in row] for row in cells])}
        d['wrist'][s] = r([av.wrist(s, a, b) for a in wgrid for b in wgrid]).copy()
        d['wrist'][s] = [x for v in d['wrist'][s] for x in v]
    for part, fn in (('spine', av.spine), ('head', av.head)):
        d[part] = {'grid': grid3.tolist(), 'table': [x for a in grid3 for b in grid3 for c in grid3 for x in r(six(fn(a, b, c)))]}
    zero = dict.fromkeys(NAMES, 0.0)
    d['hipsY'] = r([av.pose({**zero, 'HipsY': g})['hips_y'] for g in grid])
    names = ['LLegFB', 'LLegIO', 'LKnee', 'RLegFB', 'RLegIO', 'RKnee', 'SpineFB', 'SpineLR', 'SpineTW', 'LArmUp', 'LArmFB', 'LElbow', 'RArmUp', 'RArmFB', 'RElbow',
             'HeadNod', 'HeadTilt', 'HeadTurn', 'LArmTW', 'RArmTW', 'LLegTW', 'RLegTW']
    rng = np.random.default_rng(12345)
    rows = []
    for k in range(700):  # 500 个随便摆，200 个在站姿附近
        x = rng.random(len(names))
        v = [min(1, max(-1, STAND.get(n, 0.0) + (q - .5) * .3)) if k >= 500 else -0.5 + 1.5 * q if n.endswith(('Knee', 'Elbow')) else -1 + 2 * q for n, q in zip(names, x)]
        rows.append(r([*v, av.pose({**zero, **dict(zip(names, v))})['hips_y']]))
    d['hipSampleNames'], d['hipSamples'] = names, rows
    leg = {'hipOffset': av.hip_offset, 'thigh': av.thigh, 'shin': av.shin, 'foot': av.foot}
    arm = {'upper': av.upper, 'fore': av.fore, 'hand': av.hand}
    d['geom'] = {'lowest': av.lowest, 'L': leg, 'R': leg, 'arm': {'L': arm, 'R': arm}, 'body': {'hips': r(av.to_hips)},
                 'head': {'pivot': r(av.pivot), 'center': r(av.center), 'radii': r(av.radii), 'spheres': r(av.spheres)}}
    path = os.path.join(folder, 'arm_calib.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(d, f)
    with open(os.path.join(folder, 'rest_pose.json'), 'w', encoding='utf-8') as f:
        json.dump({'foot': {'L': 1.21, 'R': 1.21}, 'lowest': RAW_LOWEST, 'chest': np.eye(3).tolist(), 'hips': np.eye(3).tolist()}, f)
    return path


# ---- 人体动作：给手腕和脚踝的位置，手肘和膝盖用两段骨头解出来 ----
FPS = 30
RAW_LOWEST = 0.015
RAW_ARM, RAW_LEG = (0.29, 0.26), (0.42, 0.41)  # 真人的比例：上臂前臂、大腿小腿
RAW_FOOT = 0.14 * norm(np.array([0.0, -0.35, 0.94]))
ANKLE_UP = RAW_LOWEST - RAW_FOOT[1]
STAND_HIPS = ANKLE_UP + 0.03 + 0.825  # 站着时膝盖留一点弯


def bones(root, target, pole, a, b):
    """两段骨头从 root 够到 target，中间的关节朝 pole 那边拐。返回 (中间, 末端)。"""
    v = target - root
    dist = min(float(np.linalg.norm(v)), (a + b) * 0.998)
    v = norm(v)
    side = norm(pole - float(pole @ v) * v)
    c = (a * a + dist * dist - b * b) / (2 * a * dist)
    return root + a * (c * v + math.sqrt(max(0.0, 1 - c * c)) * side), root + dist * v


def human(clip, t):
    """clip(t) 说这一刻要什么样，这里摆成 Core-27 的关节和旋转。"""
    c = clip(t)
    j, r = np.zeros((27, 3)), np.tile(np.eye(3), (27, 1, 1))
    yaw = ry(c.get('yaw', 0.0))
    hips = yaw @ rx(c.get('pitch', 0.0)) @ rz(c.get('roll', 0.0))
    chest = hips @ rx(c.get('bend', 0.0)) @ rz(c.get('side', 0.0)) @ ry(c.get('twist', 0.0))
    head = chest @ rx(c.get('nod', 0.0)) @ rz(c.get('tilt', 0.0)) @ ry(c.get('turn', 0.0))
    j[0] = np.array([0.0, STAND_HIPS + c.get('lift', 0.0), c.get('z', 0.0)])
    r[0:4], r[4], r[5:7] = hips, chest, head
    for k in (1, 2, 3, 4):
        j[k] = j[0] + (hips if k < 3 else chest) @ np.array([0, 0.075 * k, 0])
    j[5], j[6] = j[4] + chest @ np.array([0, 0.18, 0]), j[4] + chest @ np.array([0, 0.27, 0])
    for s, side, sh in (('R', -1.0, 8), ('L', 1.0, 14)):  # 模型里左在 +x
        j[sh] = j[4] + chest @ np.array([side * 0.17, 0.11, 0.0])
        x, y, z = c[s + 'hand']  # 手腕在胸口坐标里的位置，x 往外
        px, py, pz = c.get(s + 'elbow', (0.5, -0.8, -0.6))  # 手肘往哪边拐，默认往外往下往后
        j[sh + 1], j[sh + 2] = bones(j[sh], j[4] + chest @ np.array([side * x, y, z]), chest @ np.array([side * px, py, pz]), *RAW_ARM)
        j[sh + 3] = j[sh + 2] + 0.09 * norm(norm(j[sh + 2] - j[sh + 1]) + 0.35 * (chest @ np.array([-side * 0.3, 0.2, 1.0])))
    for s, side, hp in (('R', -1.0, 19), ('L', 1.0, 23)):
        x, y, z = c.get(s + 'foot', (0.10, 0.0, 0.0))  # 脚踝相对站立的位置，跟着整个人走和转
        leg = yaw @ ry(side * 6 * RAD) @ rx(c.get(s + 'toe', 0.0))  # 膝盖朝哪
        foot = yaw @ ry(side * (6 * RAD + c.get('splay', 0.0))) @ rx(c.get(s + 'toe', 0.0))
        j[hp] = j[0] + hips @ np.array([side * 0.09, -0.03, 0.0])
        j[hp + 1], j[hp + 2] = bones(j[hp], np.array([0, ANKLE_UP + y, c.get('z', 0.0)]) + yaw @ np.array([side * x, 0, z]), leg @ np.array([side * 0.08, 0.0, 1.0]), *RAW_LEG)
        j[hp + 3] = j[hp + 2] + foot @ RAW_FOOT
        for k, a, b in ((hp, hp, hp + 1), (hp + 1, hp + 1, hp + 2)):
            down = norm(j[b] - j[a])
            fwd = leg @ Z
            fwd = norm(fwd - float(fwd @ down) * down)
            r[k] = np.stack([np.cross(-down, fwd), -down, fwd], axis=1)
        r[hp + 2] = r[hp + 3] = foot
    return j, r


def wave(t, hz, phase=0.0):
    return math.sin(2 * math.pi * (hz * t + phase))


HANG = (0.24, -0.38, 0.06)  # 手垂在身边


def idle(t):
    return {'Lhand': (0.24 + .01 * wave(t, .3), -.38, .06), 'Rhand': (0.24, -.38 + .01 * wave(t, .25), .06), 'side': .03 * wave(t, .2), 'nod': .08 * wave(t, .3),
            'turn': .25 * wave(t, .15), 'lift': -.005}


def walk(t):
    def foot(k):
        s = wave(t, 0.9, k)
        up = max(0.0, wave(t, 0.9, k + .25))
        return (0.08, 0.10 * up, 0.28 * s), 0.35 * up
    (lf, lt), (rf, rt) = foot(0.0), foot(0.5)
    a = wave(t, 0.9)
    return {'Lfoot': lf, 'Rfoot': rf, 'Ltoe': lt, 'Rtoe': rt, 'Lhand': (.22, -.36 - .05 * a, .05 - .2 * a), 'Rhand': (.22, -.36 + .05 * a, .05 + .2 * a), 'z': 1.0 * t, 'lift': -.05,
            'twist': .12 * a, 'roll': .03 * a, 'bend': .05}


def hello(t):
    return {**idle(t), 'Rhand': (.42 + .12 * wave(t, 1.6), .34, .16), 'side': -.06, 'tilt': .1 * wave(t, .5)}


def reach(t):  # 两只手在身前、身侧画圈，离身体都远
    return {'Lhand': (.42 + .08 * wave(t, .5), .05 + .25 * wave(t, .37), .26 + .08 * wave(t, .61)), 'Rhand': (.42 + .08 * wave(t, .43), .05 + .25 * wave(t, .57, .3), .26 + .08 * wave(t, .31)),
            'turn': .3 * wave(t, .3)}


def clap(t):
    x = .015 + .13 * (1 + wave(t, 1.2)) / 2
    return {'Lhand': (x, .02, .30), 'Rhand': (x, .02, .30), 'nod': .1}


def pat_head(t):  # 右手从身前绕到外侧，抬到头顶摸几下
    k = min(1.0, t / 1.5)
    k = k * k * (3 - 2 * k)
    start, by, top = np.array([.30, -.05, .30]), np.array([.55, .25, .20]), np.array([.10 + .05 * wave(t, .8), .43, .06])
    return {**idle(t), 'Rhand': tuple((1 - k) ** 2 * start + 2 * k * (1 - k) * by + k * k * top), 'Relbow': (1.0, -.4, .1)}


def squat(t):
    k = (1 - math.cos(2 * math.pi * .4 * t)) / 2
    return {'lift': -.42 * k, 'pitch': .30 * k, 'bend': .25 * k, 'Lhand': (.18, -.30 + .28 * k, .10 + .26 * k), 'Rhand': (.18, -.30 + .28 * k, .10 + .26 * k), 'Lfoot': (.14, 0, 0), 'Rfoot': (.14, 0, 0)}


def twist(t):
    return {'Lhand': (.40, .02 + .2 * wave(t, .7), .15), 'Rhand': (.40, .02 - .2 * wave(t, .7), .15), 'bend': .25 * wave(t, .45), 'side': .25 * wave(t, .35), 'twist': .4 * wave(t, .5), 'yaw': .5 * wave(t, .2),
            'turn': .6 * wave(t, .4), 'nod': .3 * wave(t, .55), 'tilt': .2 * wave(t, .3), 'lift': -.02}


def toes_out(t):  # 站直了，膝盖不动，两只脚尖往外撇再收回来
    return {**idle(t), 'splay': .6 * (1 - math.cos(2 * math.pi * .4 * t)) / 2}


def lounge(t):  # 坐着往后仰：骨盆后倾到脊柱补不回来，胸口还要立着
    k = (1 - math.cos(2 * math.pi * .25 * t)) / 2
    return {**idle(t), 'lift': -.42, 'pitch': -1.45 * k, 'bend': 1.40 * k, 'side': 0.0, 'Lfoot': (.12, 0, .35), 'Rfoot': (.12, 0, .35)}


CLIPS = {f.__name__: f for f in (idle, walk, hello, reach, clap, pat_head, squat, twist, toes_out, lounge)}


def record(clip, seconds):
    """和 tools/record_motion.py 存的 npz 同名的两个数组，另加每帧整个人朝哪。"""
    times = [i / FPS for i in range(int(seconds * FPS))]
    frames = [human(CLIPS[clip], t) for t in times]
    return {'joints': np.array([j for j, _ in frames]), 'rotmats': np.array([r for _, r in frames]), 'yaw': [CLIPS[clip](t).get('yaw', 0.0) for t in times]}


def unity(m):
    return FLIP @ m @ FLIP
