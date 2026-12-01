# SPDX-License-Identifier: AGPL-3.0-only
# 用 Unity 量出来的表反解参数：要骨头朝哪，查这个 avatar 的参数该是多少。
# 不靠公式，也不用休息角和 NEUTRAL，所以换模型只要重量一张表（VRCMOTION_CALIBRATE）。
# 表里的方向是 Unity 坐标（x 取反）。原动作的胯、胸、头、大腿、小腿、脚在 T-pose 时旋转是单位阵，
# avatar 量的也是相对 T-pose 的旋转，两边可以直接比。
# 开关（默认都开，表里没有对应数据时自动退回）：
#   RETARGET_ARM_CALIB=0 全关        RETARGET_LEG_MODE=ankle|dir|off    RETARGET_FOOT_CALIB=0
#   RETARGET_FLOOR_SOLVE=0           RETARGET_SPINE_CALIB=0             RETARGET_HEAD_CALIB=0
#   RETARGET_LEG_TWIST=0             RETARGET_WRIST_CALIB=0             RETARGET_HEAD_AVOID=0
import json
import math
import os

import numpy as np

HIPS, SPINE3, HEAD = 0, 4, 6
ARMS = (('L', 14, 15, 16, 17), ('R', 8, 9, 10, 11))
LEGS = (('L', 23, 24, 25, 26), ('R', 19, 20, 21, 22))
FLIP = np.diag([-1.0, 1.0, 1.0])
FWD = np.array([0.0, 0.0, 1.0])
LEG_THIGH_WEIGHT = float(os.environ.get('RETARGET_LEG_THIGH_WEIGHT', '0.5'))
LEG_CONTINUITY = float(os.environ.get('RETARGET_LEG_CONTINUITY', '0.15'))
HEAD_MARGIN = float(os.environ.get('RETARGET_HEAD_MARGIN', '0.04'))
# 腿：1 是脚踝到位（腿长比例不同时大腿小腿方向会偏），0 是照抄方向（脚踝位置随比例变）。膝盖弯得深时总是偏向照抄，否则跪姿会变形
LEG_IK = float(os.environ.get('RETARGET_LEG_IK', '1'))
LEG_IK_BEND_LO = float(os.environ.get('RETARGET_LEG_IK_BEND_LO', '1.3'))
LEG_IK_BEND_HI = float(os.environ.get('RETARGET_LEG_IK_BEND_HI', '2.1'))
# 膝盖关节离地至少这么高：关节在腿中间，外面还有一层肉
KNEE_CLEAR = float(os.environ.get('RETARGET_KNEE_CLEAR', '0.05'))
FOOT_YAW = os.environ.get('RETARGET_FOOT_YAW', '1') != '0'
# 手的位置：离身体近的时候按「手在身体哪个部位旁边」算，不只抄手臂方向。模型肩窄臂短时，抄方向拍手会穿过去，摸头会摸到别处
HAND_CONTACT = os.environ.get('RETARGET_HAND_CONTACT', '1') != '0'
# 脊柱弯不到要的角度时，差的部分交给胯部，保住胸口和头的朝向。坐着往后仰时骨盆后倾很大，不这样胸口会跟着胯翻过去，看着像倒立
HIP_TAKEOVER = os.environ.get('RETARGET_HIP_TAKEOVER', '1') != '0'
HIP_TAKEOVER_FREE = 0.1  # 这么多弧度以内的差不管，是查表本身的误差
UP = np.array([0.0, 1.0, 0.0])
RAW_HEAD_RADIUS = 0.09
WRIST_MAX_STEP = 0.2


def _norm(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-8 else v


def _to_unity(v):
    return np.array([-v[0], v[1], v[2]])


def _angle(a, b):
    return math.acos(max(-1.0, min(1.0, float(a @ b))))


def _six(m):
    return np.concatenate([m[:, 0], m[:, 1]])


def _mat(six):
    x, y = np.array(six[:3]), np.array(six[3:6])
    return np.stack([x, y, np.cross(x, y)], axis=1)


def _orth(m):
    x = _norm(m[:, 0])
    y = _norm(m[:, 1] - float(m[:, 1] @ x) * x)
    return np.stack([x, y, np.cross(x, y)], axis=1)


def _axis_angle(m):
    ang = math.acos(max(-1.0, min(1.0, (float(np.trace(m)) - 1.0) / 2.0)))
    if ang < 1e-6:
        return np.array([1.0, 0.0, 0.0]), 0.0
    axis = np.array([m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1]])
    n = np.linalg.norm(axis)
    if n < 1e-9:  # 正好 180 度：取对角线最大的那一列
        k = int(np.argmax(np.diag(m)))
        axis = _norm(m[:, k] + np.eye(3)[k])
        return axis, ang
    return axis / n, ang


def _axis_rot(axis, ang):
    k = np.array([[0.0, -axis[2], axis[1]], [axis[2], 0.0, -axis[0]], [-axis[1], axis[0], 0.0]])
    return np.eye(3) + math.sin(ang) * k + (1.0 - math.cos(ang)) * (k @ k)


def _pitch_roll(r, yaw):
    """和上游 retarget_core 一样拆胯部：先绕左右轴俯仰，再绕俯仰后的前后轴侧倾，相对 heading。"""
    t = -yaw
    fwd_w = np.array([math.sin(t), 0.0, math.cos(t)])
    face = np.stack([np.cross(UP, fwd_w), UP, fwd_w], axis=1)
    rl = face.T @ r
    up_l, fwd_l = rl @ UP, rl @ FWD
    p = math.atan2(-fwd_l[1], fwd_l[2])
    return p, math.atan2(-up_l[0], up_l[1] * math.cos(p) + up_l[2] * math.sin(p))


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def _branch(x, grid):
    """弯曲角查表用：只留从最大到最小这一段单调的，模型过伸折回来的部分丢掉。返回按角度升序的 (角度, 参数)。"""
    x = np.array(x)
    lo, hi = sorted((int(np.argmin(x)), int(np.argmax(x))))
    xs, gs = x[lo:hi + 1], grid[lo:hi + 1]
    order = np.argsort(xs)
    return xs[order], gs[order]


class Grid:
    def __init__(self, values):
        self.v = np.array(values, dtype=float)
        self.n = len(self.v)
        self.step = float(self.v[1] - self.v[0])
        self.m2 = np.meshgrid(self.v, self.v, indexing='ij')
        self.m3 = None

    def _cell(self, a):
        x = (a - self.v[0]) / self.step
        i = min(self.n - 2, max(0, int(math.floor(x))))
        return i, x - i

    def sample2(self, table, a, b):
        """双线性取值和两个方向的导数。"""
        i, fx = self._cell(a)
        j, fy = self._cell(b)
        c00, c01, c10, c11 = table[i, j], table[i, j + 1], table[i + 1, j], table[i + 1, j + 1]
        val = (1 - fx) * ((1 - fy) * c00 + fy * c01) + fx * ((1 - fy) * c10 + fy * c11)
        da = ((1 - fy) * (c10 - c00) + fy * (c11 - c01)) / self.step
        db = ((1 - fx) * (c01 - c00) + fx * (c11 - c10)) / self.step
        return val, da, db

    def solve2(self, table, u, prev, continuity=0.02):
        cost = ((table - u) ** 2).sum(-1)
        if prev is not None:
            cost = cost + continuity * ((self.m2[0] - prev[0]) ** 2 + (self.m2[1] - prev[1]) ** 2)
        i, j = np.unravel_index(int(np.argmin(cost)), cost.shape)
        a, b = float(self.v[i]), float(self.v[j])
        for _ in range(4):
            val, da, db = self.sample2(table, a, b)
            r = val - u
            jtj = np.array([[da @ da + 1e-3, da @ db], [da @ db, db @ db + 1e-3]])
            step = np.linalg.solve(jtj, -np.array([da @ r, db @ r]))
            a = float(np.clip(a + step[0], -1.0, 1.0))
            b = float(np.clip(b + step[1], -1.0, 1.0))
        return a, b

    def sample3(self, t, a, b, c):
        i, fx = self._cell(a)
        j, fy = self._cell(b)
        k, fz = self._cell(c)
        c000, c001, c010, c011 = t[i, j, k], t[i, j, k + 1], t[i, j + 1, k], t[i, j + 1, k + 1]
        c100, c101, c110, c111 = t[i + 1, j, k], t[i + 1, j, k + 1], t[i + 1, j + 1, k], t[i + 1, j + 1, k + 1]
        c00, c01 = c000 * (1 - fz) + c001 * fz, c010 * (1 - fz) + c011 * fz
        c10, c11 = c100 * (1 - fz) + c101 * fz, c110 * (1 - fz) + c111 * fz
        c0, c1 = c00 * (1 - fy) + c01 * fy, c10 * (1 - fy) + c11 * fy
        val = c0 * (1 - fx) + c1 * fx
        da = (c1 - c0) / self.step
        db = ((1 - fx) * (c01 - c00) + fx * (c11 - c10)) / self.step
        d0 = (c001 - c000) * (1 - fy) + (c011 - c010) * fy
        d1 = (c101 - c100) * (1 - fy) + (c111 - c110) * fy
        dc = (d0 * (1 - fx) + d1 * fx) / self.step
        return val, da, db, dc

    def solve3(self, table, target, prev, continuity=0.01):
        if self.m3 is None:
            self.m3 = np.meshgrid(self.v, self.v, self.v, indexing='ij')
        cost = ((table - target) ** 2).sum(-1)
        if prev is not None:
            for m, p in zip(self.m3, prev):
                cost = cost + continuity * (m - p) ** 2
        i, j, k = np.unravel_index(int(np.argmin(cost)), cost.shape)
        x = np.array([self.v[i], self.v[j], self.v[k]])
        for _ in range(4):
            val, da, db, dc = self.sample3(table, *x)
            jac = np.stack([da, db, dc], axis=1)
            step = np.linalg.solve(jac.T @ jac + 1e-3 * np.eye(3), -(jac.T @ (val - target)))
            x = np.clip(x + step, -1.0, 1.0)
        return tuple(float(v) for v in x)


class ArmCalib:
    def __init__(self, path, rest):
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
        self.avatar = d.get('avatar', '')
        self.grid = Grid(d['grid'])
        grid = self.grid.v
        self.chest_rest = np.array(rest['chest'])
        self.hips_rest = np.array(rest['hips'])
        self.raw_foot_rest = rest.get('foot', {})
        self.leg_mode = os.environ.get('RETARGET_LEG_MODE', 'ankle') if 'legs' in d else 'off'
        self.use_foot = os.environ.get('RETARGET_FOOT_CALIB', '1') != '0' and 'legs' in d
        self.use_floor = os.environ.get('RETARGET_FLOOR_SOLVE', '1') != '0' and 'geom' in d and 'lowest' in rest
        self.geom = d.get('geom', {})
        # 站着时实测脚比该在的位置高多少（tools/floor_bias.mjs 从渲染结果算，写进表）
        self.floor_bias = float(d.get('floorBias', 0.0))
        if 'geom' in d and 'lowest' not in rest:
            print('arm_calib: rest_pose.json 没有 lowest，地面解关了，重跑 measure_chest.py', flush=True)
        if self.use_floor:
            self.raw_lowest = float(rest['lowest'])
            hy = np.array(d['hipsY'])
            order = np.argsort(hy)
            self.hips_y, self.hips_y_value = hy[order], grid[order]

        # 躯干和头：三个参数对应一个旋转
        self.spine = self.head = None
        self.c0 = self.h0 = None
        if 'spine' in d and os.environ.get('RETARGET_SPINE_CALIB', '1') != '0':
            self.spine_grid = Grid(d['spine']['grid'])
            n = self.spine_grid.n
            self.spine = np.array(d['spine']['table']).reshape(n, n, n, 6)
            self.h0, self.c0 = _mat(d['h0']), _mat(d['c0'])
        if 'head' in d and os.environ.get('RETARGET_HEAD_CALIB', '1') != '0':
            self.head_grid = Grid(d['head']['grid'])
            n = self.head_grid.n
            self.head = np.array(d['head']['table']).reshape(n, n, n, 6)
        self.wrist = None
        if 'wrist' in d and os.environ.get('RETARGET_WRIST_CALIB', '1') != '0':
            self.wrist_grid = Grid(d['wrist']['grid'])
            n = self.wrist_grid.n
            self.wrist = {s: np.array(d['wrist'][s]).reshape(n, n, 3) for s in 'LR' if s in d['wrist']}
        self.use_avoid = (os.environ.get('RETARGET_HEAD_AVOID', '1') != '0' and 'head' in self.geom and 'arm' in self.geom)
        if self.use_avoid:
            g = self.geom['head']
            self.head_pivot = np.array(g['pivot'])
            self.head_center = np.array(g['center'])
            self.head_radii = np.array(g['radii'])
            self.head_spheres = np.array(g.get('spheres') or [])
            self.arm_len = self.geom['arm']

        self.use_contact = HAND_CONTACT and self.use_avoid and 'body' in self.geom and self.c0 is not None
        self.arms = {}
        self.legs = {}
        self.feet = {}
        for s, *_ in ARMS:
            t = d[s]
            bend, value = _branch(t['bend'], grid)
            gain = float(t['twistGain'])
            if abs(gain) < 0.1:
                print(f'arm_calib: {s} 手臂扭转增益太小（{gain:.3f}），不解扭转', flush=True)
                gain = 0.0
            self.arms[s] = {'u': np.array(t['u']), 'f0': np.array(t['f0']), 'gain': gain, 'bend': bend, 'value': value}
            if 's' in t:
                self.arms[s]['s'] = np.array(t['s'])
            if 'legs' in d:
                t = d['legs'][s]
                bend, value = _branch(t['bend'], grid)
                u = np.array(t['u'])
                leg = {'u': u, 'bend': bend, 'value': value}
                if 's0' in t:
                    # 膝盖只能在一个平面里弯：大腿方向加这个平面的法向，给定弯曲角就知道小腿朝哪
                    s0 = np.array(t['s0'])
                    p = s0 - (s0 * u).sum(-1, keepdims=True) * u
                    leg['p'] = p / np.maximum(np.linalg.norm(p, axis=-1, keepdims=True), 1e-6)
                gain = float(t.get('twistGain', 0.0))
                if abs(gain) >= 0.1 and os.environ.get('RETARGET_LEG_TWIST', '1') != '0':
                    leg['gain'] = gain
                self.legs[s] = leg
                t = d['legs'].get(s + 'foot')
                if t is not None:
                    angle, value = _branch(t['angle'], grid)
                    self.feet[s] = {'rest': float(t['rest']), 'angle': angle, 'value': value}
                    if 'dir' in t:
                        self.feet[s]['dir'] = FLIP @ np.array(t['dir'])

        self.hip_w = None
        if self.use_floor and 'hipSamples' in d and self.legs:
            self._fit_hip_model(d)
        print(f"arm_calib: avatar '{self.avatar}', floorBias {self.floor_bias:+.4f}, "
              f"spine {self.spine is not None}, head {self.head is not None}, wrist {self.wrist is not None}, "
              f"leg twist {'gain' in self.legs.get('L', {})}, head avoid {self.use_avoid}", flush=True)

    def _hip_features(self, p):
        """p：参数名到值。胯骨相对身体重心的高度差。Unity 的 RootT 是身体重心，等于各部分位置的加权平均，
        而各部分的高度正比于骨头方向的 y 分量，所以对这些分量是线性的。"""
        if self.spine is not None and 'HeadNod' in self.hip_names:
            return self._hip_features_parts(p)
        row = [1.0, p['SpineFB'], p['SpineFB'] ** 2, p['SpineLR'] ** 2, p['SpineTW'] ** 2]
        for s in 'LR':
            t = self.legs[s]
            a, b = p[s + 'LegFB'], p[s + 'LegIO']
            u = self.grid.sample2(t['u'], a, b)[0]
            pp = self.grid.sample2(t['p'], a, b)[0]
            tw = p.get(s + 'LegTW', 0.0)
            if tw and 'gain' in t:
                pp = _rotate(pp, _norm(u), tw * t['gain'])
            order = np.argsort(t['value'])
            bend = float(np.interp(p[s + 'Knee'], t['value'][order], t['bend'][order]))
            sh = math.cos(bend) * u + math.sin(bend) * pp
            row += [u[1], sh[1], u[2], sh[2], u[1] * sh[1]]
            at = self.arms[s]
            au = self.grid.sample2(at['u'], p[s + 'ArmUp'], p[s + 'ArmFB'])[0]
            row += [au[1], au[2]]
        return row

    def _hip_features_parts(self, p):
        val = self.spine_grid.sample3(self.spine, p['SpineFB'], p['SpineLR'], p['SpineTW'])[0]
        chest = _mat(val)
        row = [1.0, *chest[1]]
        if self.head is not None:
            head = chest @ _mat(self.head_grid.sample3(self.head, p['HeadNod'], p['HeadTilt'], p['HeadTurn'])[0])
            row += list(head[1])
        for s in 'LR':
            t = self.legs[s]
            a, b = p[s + 'LegFB'], p[s + 'LegIO']
            u = self.grid.sample2(t['u'], a, b)[0]
            pp = self.grid.sample2(t['p'], a, b)[0]
            tw = p.get(s + 'LegTW', 0.0)
            if tw and 'gain' in t:
                pp = _rotate(pp, _norm(u), tw * t['gain'])
            order = np.argsort(t['value'])
            bend = float(np.interp(p[s + 'Knee'], t['value'][order], t['bend'][order]))
            sh = math.cos(bend) * u + math.sin(bend) * pp
            row += [u[1], sh[1]]
            at = self.arms[s]
            au = _norm(self.grid.sample2(at['u'], p[s + 'ArmUp'], p[s + 'ArmFB'])[0])
            f0 = self.grid.sample2(at['f0'], p[s + 'ArmUp'], p[s + 'ArmFB'])[0]
            w0 = _norm(f0 - float(f0 @ au) * au)
            w0 = _rotate(w0, au, p.get(s + 'ArmTW', 0.0) * at['gain'])
            order = np.argsort(at['value'])
            arm_bend = float(np.interp(p[s + 'Elbow'], at['value'][order], at['bend'][order]))
            fo = math.cos(arm_bend) * au + math.sin(arm_bend) * w0
            # 手臂挂在胸上，跟着胸转
            row += [float(chest[1] @ au), float(chest[1] @ fo)]
        return row

    def _fit_hip_model(self, d):
        names = d['hipSampleNames']
        self.hip_names = set(names)
        rows = np.array(d['hipSamples'])
        x = np.array([self._hip_features(dict(zip(names, r[:-1]))) for r in rows])
        y = rows[:, -1]
        n = len(y)
        # 站立附近的样本（排在后面）权重大一些：平时大多站着，脚悬空最显眼
        weight = np.ones(n)
        if n > 500:
            weight[500:] = 4.0
        held = np.arange(n) % 5 == 0
        w, *_ = np.linalg.lstsq((x * weight[:, None])[~held], (y * weight)[~held], rcond=None)
        res = y[held] - x[held] @ w
        near = held & (np.arange(n) >= 500)
        self.hip_w, *_ = np.linalg.lstsq(x * weight[:, None], y * weight, rcond=None)
        hy = np.array(d['hipsY'])
        self.hip_table_mid = float(np.interp(0.0, self.grid.v, hy))
        msg = f'hip model: held-out residual {res.std():.3f}, max {np.abs(res).max():.3f}'
        if near.any():
            rn = y[near] - x[near] @ w
            msg += f'; near stand mean {rn.mean():+.3f}, std {rn.std():.3f}'
        print(msg, flush=True)

    def solve_arm(self, side, u, f, st):
        t = self.arms[side]
        prev = st.get(side)
        a, b = self.grid.solve2(t['u'], u, prev)
        up = _norm(self.grid.sample2(t['u'], a, b)[0])
        bend = _angle(up, f)
        elbow = float(np.interp(bend, t['bend'], t['value']))
        f0 = self.grid.sample2(t['f0'], a, b)[0]
        w0 = _norm(f0 - float(f0 @ up) * up)
        prev_tw = prev[2] if prev is not None else 0.0
        if t['gain']:
            fp = f - float(f @ up) * up
            psi = math.atan2(float(up @ np.cross(w0, fp)), float(w0 @ fp))
            target = prev_tw * t['gain']
            psi += round((target - psi) / (2 * math.pi)) * 2 * math.pi  # 别在 ±180 度跳
            tw = psi / t['gain']
            # 手臂伸直时扭转没有定义，渐渐留着上一帧的，免得一弯就猛转
            w = max(0.0, min(1.0, (bend - 0.15) / 0.35))
            tw = max(-1.0, min(1.0, w * tw + (1.0 - w) * prev_tw))
        else:
            tw = 0.0
        st[side] = (a, b, tw)
        # 真正摆出来的样子：手腕和躲头都要用
        wr = _rotate(w0, up, tw * t['gain'])
        real_bend = float(np.clip(bend, t['bend'][0], t['bend'][-1]))
        return a, b, tw, elbow, up, math.cos(real_bend) * up + math.sin(real_bend) * wr, np.cross(up, wr)

    def _avoid_head(self, side, a, b, up, f, hand, head_rel):
        """手或手臂进了头就往外推。头的大小和肩宽是这个模型量出来的，所以模型头大才会推。没有肩膀表时用不了。"""
        t = self.arms[side]
        if 's' not in t:
            return None
        ln = self.arm_len[side]
        s = self.grid.sample2(t['s'], a, b)[0]
        axes = self.c0 @ head_rel if self.c0 is not None else head_rel
        center = (self.c0 if self.c0 is not None else np.eye(3)) @ (self.head_pivot + head_rel @ self.head_center)
        radii = self.head_radii
        limit = 1.0 + HEAD_MARGIN / float(radii.min())

        def to_q(p):
            return (axes.T @ (p - center)) / radii

        balls = []
        if len(self.head_spheres):
            base = self.c0 if self.c0 is not None else np.eye(3)
            for sx, sy, sz, r in self.head_spheres:
                balls.append((base @ (self.head_pivot + head_rel @ np.array([sx, sy, sz])), float(r) + HEAD_MARGIN))

        def closest(p0, p1, c):
            d = p1 - p0
            k = float(np.clip((c - p0) @ d / max(float(d @ d), 1e-9), 0.0, 1.0))
            return p0 + k * d

        e, w, moved = s + ln['upper'] * up, None, False
        w = e + ln['fore'] * f
        for _ in range(3):
            tip = w + ln['hand'] * hand
            worst, seg = None, None
            for name, p0, p1 in (('upper', s, e), ('fore', e, w), ('hand', w, tip)):
                if balls:
                    for c, r in balls:
                        q = closest(p0, p1, c)
                        depth = r - float(np.linalg.norm(q - c))
                        if depth > 0 and (worst is None or depth > worst):
                            worst, seg = depth, (name, _norm(q - c) * depth)
                    continue
                q0, q1 = to_q(p0), to_q(p1)
                dq = q1 - q0
                k = float(np.clip(-(q0 @ dq) / max(float(dq @ dq), 1e-9), 0.0, 1.0))
                q = q0 + k * dq
                dist = float(np.linalg.norm(q))
                if dist < limit and (worst is None or limit - dist > worst):
                    worst, seg = limit - dist, (name, axes @ ((_norm(q) * limit - q) * radii))
            if worst is None:
                break
            name, push = seg
            moved = True
            if name == 'upper':
                e2 = s + ln['upper'] * _norm(e + push - s)
                w = w + push
                e = e2
            else:
                # 手腕挪过去，手肘按两段骨头的长度重新算，弯的方向不变
                w = w + push
                v = w - s
                dist = float(np.clip(np.linalg.norm(v), abs(ln['upper'] - ln['fore']) + 1e-3, (ln['upper'] + ln['fore']) * 0.999))
                vn = _norm(v)
                w = s + vn * dist
                pole = (e - s) - float((e - s) @ vn) * vn
                pole = _norm(pole)
                cos_a = float(np.clip((ln['upper'] ** 2 + dist ** 2 - ln['fore'] ** 2) / (2 * ln['upper'] * dist), -1.0, 1.0))
                e = s + ln['upper'] * (cos_a * vn + math.sqrt(1 - cos_a * cos_a) * pole)
        if not moved:
            return None
        return _norm(e - s), _norm(w - e)

    def _hips_take_over(self, out, r_h, r_c, x):
        want = FLIP @ (r_h.T @ r_c) @ FLIP
        got = _orth(_mat(self.spine_grid.sample3(self.spine, *x)[0]))
        axis, ang = _axis_angle(want @ got.T)
        if ang <= HIP_TAKEOVER_FREE or '_yaw' not in out:
            return r_h
        # 只转超出的那部分，过门槛时不会一下跳过去
        new = r_h @ FLIP @ _axis_rot(axis, ang - HIP_TAKEOVER_FREE) @ FLIP
        p0, q0 = _pitch_roll(r_h, out['_yaw'])
        p1, q1 = _pitch_roll(new, out['_yaw'])
        out['HipsPitch'] = float(np.clip(out['HipsPitch'] + _wrap(p1 - p0) / math.pi, -1.0, 1.0))
        out['HipsRoll'] = float(np.clip(out['HipsRoll'] + _wrap(q1 - q0) / math.pi, -1.0, 1.0))
        return new

    def _two_bone(self, s, target, pole, upper, fore):
        v = target - s
        dist = float(np.clip(np.linalg.norm(v), abs(upper - fore) + 1e-3, (upper + fore) * 0.999))
        vn = _norm(v)
        p = pole - float(pole @ vn) * vn
        if np.linalg.norm(p) < 1e-3:
            return None
        p = _norm(p)
        cos_a = float(np.clip((upper ** 2 + dist ** 2 - fore ** 2) / (2 * upper * dist), -1.0, 1.0))
        u = cos_a * vn + math.sqrt(1 - cos_a * cos_a) * p
        return u, _norm(s + vn * dist - (s + upper * u))

    def _hand_targets(self, joints, to_chest, head_rel, rel_spine, pose):
        """每只手的目标：离身体部位远时就是抄手臂方向的结果，近时跟着那个部位走。两只手靠近时，手之间的距离按手臂比例保持。"""
        body = self.geom['body']
        chest_j = joints[SPINE3]
        raw_hips = to_chest @ (joints[HIPS] - chest_j)
        raw_head = to_chest @ (joints[HEAD] - chest_j) + self.c0 @ head_rel @ np.array([0.0, 0.08, 0.02])
        av_hips = self.c0 @ (rel_spine.T @ np.array(body['hips']))
        av_head = self.c0 @ (self.head_pivot + head_rel @ self.head_center)
        head_scale = float(np.clip(self.head_radii.min() / RAW_HEAD_RADIUS, 1.0, 2.0))
        raw_wrist = {}
        targets = {}
        scale = {}
        # 多大程度按位置解：离身体部位远就照抄方向。上臂前臂的比例和原动作不同，按位置解会让手臂方向偏
        strength = {}
        for side, sh, el, wr, he in ARMS:
            ln = self.arm_len[side]
            a, b = pose[side]
            s_a = self.grid.sample2(self.arms[side]['s'], a, b)[0]
            raw_len = np.linalg.norm(joints[el] - joints[sh]) + np.linalg.norm(joints[wr] - joints[el])
            k = (ln['upper'] + ln['fore']) / raw_len
            scale[side] = k
            w_r = to_chest @ (joints[wr] - chest_j)
            s_r = to_chest @ (joints[sh] - chest_j)
            raw_wrist[side] = w_r
            total = 1.0
            acc = s_a + k * (w_r - s_r)
            for raw_p, av_p, radius, sc, reach in ((np.zeros(3), np.zeros(3), 0.12, k, 0.06), (raw_hips, av_hips, 0.12, k, 0.06), (raw_head, av_head, RAW_HEAD_RADIUS, head_scale, 0.02)):
                d = max(0.0, float(np.linalg.norm(w_r - raw_p)) - radius)
                w = (reach / (d + reach / 3.0)) ** 2
                acc = acc + w * (av_p + sc * (w_r - raw_p))
                total += w
            targets[side] = acc / total
            strength[side] = (total - 1.0) / total
        gap_r = raw_wrist['L'] - raw_wrist['R']
        g = float(np.linalg.norm(gap_r))
        w = max(0.0, min(1.0, (0.35 - g) / 0.2))
        if w > 0.0:
            k = (scale['L'] + scale['R']) / 2.0
            fix = w * (k * gap_r - (targets['L'] - targets['R'])) / 2.0
            targets['L'] = targets['L'] + fix
            targets['R'] = targets['R'] - fix
            for side in 'LR':
                strength[side] = max(strength[side], w)
        return targets, strength

    def _solve_leg_twist(self, side, joints, rotmats, to_hips, st):
        """有大腿扭转参数：脚踝到位，膝盖朝向跟原动作，脚尖也就跟上了。"""
        t = self.legs[side]
        g = self.geom[side]
        _, hip, knee, ankle, _ = next(x for x in LEGS if x[0] == side)
        lt, ls = g['thigh'], g['shin']
        raw_len = np.linalg.norm(joints[knee] - joints[hip]) + np.linalg.norm(joints[ankle] - joints[knee])
        scale = (lt + ls) / raw_len
        v = to_hips @ (joints[ankle] - joints[hip]) * scale
        dist = float(np.clip(np.linalg.norm(v), abs(lt - ls) + 1e-3, (lt + ls) * 0.999))
        vn = _norm(v)
        u_raw = _norm(to_hips @ (joints[knee] - joints[hip]))
        # 原动作的大腿骨朝向：膝盖往小腿弯的方向。T-pose 时小腿往后弯，也就是 -z
        back = to_hips @ (rotmats[hip] @ -FWD)
        if FOOT_YAW:
            # 腿伸直时膝盖朝向看不见，看得见的是脚尖。没有脚的扭转参数，让大腿扭转把脚尖带过去
            back = to_hips @ (rotmats[ankle] @ -FWD)
        pole = u_raw - float(u_raw @ vn) * vn
        if np.linalg.norm(pole) < 0.03:
            pole = -(back - float(back @ vn) * vn)
        pole = _norm(pole)
        cos_a = float(np.clip((lt * lt + dist * dist - ls * ls) / (2 * lt * dist), -1.0, 1.0))
        u = cos_a * vn + math.sqrt(1 - cos_a * cos_a) * pole
        s = _norm(dist * vn - lt * u)
        s_raw = _norm(to_hips @ (joints[ankle] - joints[knee]))
        ik = LEG_IK * max(0.0, min(1.0, (LEG_IK_BEND_HI - _angle(u_raw, s_raw)) / (LEG_IK_BEND_HI - LEG_IK_BEND_LO)))
        u = _norm(ik * u + (1.0 - ik) * u_raw)
        s = _norm(ik * s + (1.0 - ik) * s_raw)
        st['ik' + side] = ik
        key = 'leg' + side
        a, b = self.grid.solve2(t['u'], u, st.get(key), LEG_CONTINUITY)
        st[key] = (a, b)
        up = _norm(self.grid.sample2(t['u'], a, b)[0])
        bend = _angle(u, s)
        p0 = self.grid.sample2(t['p'], a, b)[0]
        p0 = _norm(p0 - float(p0 @ up) * up)
        # 膝盖快伸直时弯曲平面没定义，这时听大腿骨的
        w = max(0.0, min(1.0, (bend - 0.15) / 0.35))
        want = w * _norm(s - float(s @ up) * up) + (1.0 - w) * _norm(back - float(back @ up) * up)
        psi = math.atan2(float(up @ np.cross(p0, want)), float(p0 @ want))
        tw = max(-1.0, min(1.0, psi / t['gain']))
        p_real = _rotate(p0, up, tw * t['gain'])
        real_bend = float(np.clip(bend, t['bend'][0], t['bend'][-1]))
        shin = math.cos(real_bend) * up + math.sin(real_bend) * p_real
        st['fk' + side] = (up, shin)
        return a, b, float(np.interp(bend, t['bend'], t['value'])), tw, scale, shin

    def _solve_leg_ankle(self, side, joints, to_hips, st):
        """让脚踝到位：原动作胯到脚踝的向量按腿长缩放，先由距离定膝盖弯曲，再找大腿朝向。没有大腿扭转参数时用这个。"""
        t = self.legs[side]
        g = self.geom[side]
        _, hip, knee, ankle, _ = next(x for x in LEGS if x[0] == side)
        lt, ls = g['thigh'], g['shin']
        raw_len = np.linalg.norm(joints[knee] - joints[hip]) + np.linalg.norm(joints[ankle] - joints[knee])
        scale = (lt + ls) / raw_len
        v = to_hips @ (joints[ankle] - joints[hip]) * scale
        dist = float(np.clip(np.linalg.norm(v), abs(lt - ls) + 1e-3, (lt + ls) * 0.999))
        v = _norm(v) * dist
        bend = math.pi - math.acos(float(np.clip((lt * lt + ls * ls - dist * dist) / (2 * lt * ls), -1.0, 1.0)))
        reach = lt * t['u'] + ls * (math.cos(bend) * t['u'] + math.sin(bend) * t['p'])
        key = 'leg' + side
        # 腿弯得深时，脚踝到位的解不止一个，会一帧翻到另一头。同时贴近原动作的大腿方向，并偏向上一帧的解
        u_raw = _norm(to_hips @ (joints[knee] - joints[hip]))
        table = np.concatenate([reach / (lt + ls), LEG_THIGH_WEIGHT * t['u']], axis=-1)
        target = np.concatenate([v / (lt + ls), LEG_THIGH_WEIGHT * u_raw])
        a, b = self.grid.solve2(table, target, st.get(key), LEG_CONTINUITY)
        st[key] = (a, b)
        up = _norm(self.grid.sample2(t['u'], a, b)[0])
        p = self.grid.sample2(t['p'], a, b)[0]
        real_bend = float(np.clip(bend, t['bend'][0], t['bend'][-1]))
        shin = math.cos(real_bend) * up + math.sin(real_bend) * _norm(p - float(p @ up) * up)
        st['fk' + side] = (up, shin)
        return a, b, float(np.interp(bend, t['bend'], t['value'])), scale, shin

    def apply(self, retargeter, out, joints, rotmats):
        st = retargeter.__dict__.setdefault('_arm_state', {})
        r_h, r_c = rotmats[HIPS], rotmats[SPINE3]
        if self.spine is not None:
            x = self.spine_grid.solve3(self.spine, _six(FLIP @ (r_h.T @ r_c) @ FLIP), st.get('spine'))
            st['spine'] = x
            out['SpineFB'], out['SpineLR'], out['SpineTW'] = x
            if HIP_TAKEOVER:
                r_h = self._hips_take_over(out, r_h, r_c, x)
            to_chest = self.c0 @ FLIP @ r_c.T
            to_hips = self.h0 @ FLIP @ r_h.T
        else:
            to_chest = FLIP @ self.chest_rest @ r_c.T
            to_hips = FLIP @ self.hips_rest @ r_h.T
        head_rel = FLIP @ (r_c.T @ rotmats[HEAD]) @ FLIP
        if self.head is not None:
            x = self.head_grid.solve3(self.head, _six(head_rel), st.get('head'))
            st['head'] = x
            out['HeadNod'], out['HeadTilt'], out['HeadTurn'] = x
        targets = None
        if self.use_contact:
            pose = {}
            prev = {side: st.get(side) for side, *_ in ARMS}
            for side, sh, el, wr, he in ARMS:
                pose[side] = self.solve_arm(side, _norm(to_chest @ (joints[el] - joints[sh])), _norm(to_chest @ (joints[wr] - joints[el])), st)[:2]
                st[side] = prev[side] if prev[side] is not None else st[side]
            rel_spine = FLIP @ (r_h.T @ r_c) @ FLIP
            targets, strength = self._hand_targets(joints, to_chest, head_rel, rel_spine, pose)
        for side, sh, el, wr, he in ARMS:
            u = _norm(to_chest @ (joints[el] - joints[sh]))
            f = _norm(to_chest @ (joints[wr] - joints[el]))
            hand = _norm(to_chest @ (joints[he] - joints[wr]))
            a, b, tw, elbow, up, fr, n = self.solve_arm(side, u, f, st)
            if targets is not None:
                ln = self.arm_len[side]
                s_a = self.grid.sample2(self.arms[side]['s'], a, b)[0]
                solved = self._two_bone(s_a, targets[side], to_chest @ (joints[el] - joints[sh]), ln['upper'], ln['fore'])
                if solved is not None:
                    k = strength[side]
                    a, b, tw, elbow, up, fr, n = self.solve_arm(side, _norm((1 - k) * u + k * solved[0]), _norm((1 - k) * f + k * solved[1]), st)
            if self.use_avoid:
                pushed = self._avoid_head(side, a, b, up, fr, hand, head_rel)
                if pushed is not None:
                    a, b, tw, elbow, up, fr, n = self.solve_arm(side, pushed[0], pushed[1], st)
            out[f'{side}ArmUp'], out[f'{side}ArmFB'], out[f'{side}ArmTW'], out[f'{side}Elbow'] = a, b, tw, elbow
            if self.wrist is not None and side in self.wrist:
                # 手指向哪，放进前臂自己的坐标里查表。前臂的坐标由手肘的转轴定，手臂伸直时也有定义
                frame = np.stack([fr, n, np.cross(fr, n)])
                key = 'wrist' + side
                ud, io = self.wrist_grid.solve2(self.wrist[side], frame @ hand, st.get(key))
                st[key] = (ud, io)
                out[f'{side}WristUD'], out[f'{side}WristIO'] = ud, io
        scales = {}
        for side, hip, knee, ankle, toe in LEGS:
            leg = self.legs.get(side, {})
            shin = _norm(to_hips @ (joints[ankle] - joints[knee]))
            if self.leg_mode == 'ankle' and 'p' in leg and side in self.geom:
                if 'gain' in leg:
                    a, b, kn, tw, scales[side], shin = self._solve_leg_twist(side, joints, rotmats, to_hips, st)
                    out[f'{side}LegTW'] = tw
                else:
                    a, b, kn, scales[side], shin = self._solve_leg_ankle(side, joints, to_hips, st)
                out[f'{side}LegFB'], out[f'{side}LegIO'], out[f'{side}Knee'] = a, b, kn
            elif self.leg_mode in ('dir', 'ankle') and leg:
                key = 'leg' + side
                u = _norm(to_hips @ (joints[knee] - joints[hip]))
                a, b = self.grid.solve2(leg['u'], u, st.get(key))
                st[key] = (a, b)
                out[f'{side}LegFB'], out[f'{side}LegIO'] = a, b
                out[f'{side}Knee'] = float(np.interp(_angle(u, shin), leg['bend'], leg['value']))
            if self.use_foot and side in self.feet and 'dir' in self.feet[side]:
                # 原动作的脚转了多少，这个模型的脚骨也转那么多，就是脚骨该朝的方向。相对 avatar 真正摆出来的小腿算夹角，脚才贴地
                t = self.feet[side]
                want = _norm(to_hips @ (rotmats[ankle] @ t['dir']))
                out[f'{side}FootUD'] = float(np.interp(_angle(shin, want), t['angle'], t['value']))
            elif self.use_foot and side in self.feet and side in self.raw_foot_rest:
                t = self.feet[side]
                raw = _angle(shin, _norm(to_hips @ (joints[toe] - joints[ankle])))
                out[f'{side}FootUD'] = float(np.interp(t['rest'] + raw - self.raw_foot_rest[side], t['angle'], t['value']))
        # 手腕一帧最多动这么多，免得手腕突然甩一下
        for name in ('LWristUD', 'LWristIO', 'RWristUD', 'RWristIO'):
            prev = st.get(name)
            if prev is not None:
                out[name] = float(np.clip(out[name], prev - WRIST_MAX_STEP, prev + WRIST_MAX_STEP))
            st[name] = out[name]
        if self.use_floor:
            out['HipsY'] = self._floor_solve(retargeter, joints, scales, out, st, to_hips)

    def _floor_solve(self, retargeter, joints, scales, out, st, to_hips):
        """让 avatar 的脚和原动作离地一样高。各模型腿长比例不同，照抄胯高会穿地或悬空。"""
        hips = joints[HIPS]
        low_offset = float('inf')
        knee_offset = float('inf')
        leg_scale = []
        for side, hip, knee, ankle, toe in LEGS:
            g = self.geom[side]
            hip_y = g['hipOffset'] * _norm(joints[hip] - hips)[1]
            thigh_y = g['thigh'] * _norm(joints[knee] - joints[hip])[1]
            y = hip_y + thigh_y + g['shin'] * _norm(joints[ankle] - joints[knee])[1]
            raw_len = np.linalg.norm(joints[knee] - joints[hip]) + np.linalg.norm(joints[ankle] - joints[knee])
            scale = scales.get(side, (g['thigh'] + g['shin']) / raw_len)
            leg_scale.append(scale)
            fk = st.get('fk' + side)
            if fk is not None:
                # 解出来的腿不一定到得了要的方向（肌肉有上限），脚实际在哪要按解出来的算
                up_world = to_hips.T @ fk[0]
                shin_world = to_hips.T @ fk[1]
                thigh_y = g['thigh'] * float(up_world[1])
                y = hip_y + thigh_y + g['shin'] * float(shin_world[1])
            low_offset = min(low_offset, y, y + g['foot'] * _norm(joints[toe] - joints[ankle])[1])
            knee_offset = min(knee_offset, hip_y + thigh_y)
        raw_low = min(float(joints[j][1]) for _, _, _, ankle, toe in LEGS for j in (ankle, toe))
        floor = float(getattr(retargeter, '_floor', 0.0))  # 上游的悬空修正，原动作整体漂起来时扣掉
        # 跳起来多高也按腿长缩放，腿短的模型跳得矮
        air = max(0.0, raw_low - floor - self.raw_lowest) * float(np.mean(leg_scale))
        target_low = self.geom['lowest'] + air - self.floor_bias
        hip_y = max(target_low - low_offset, KNEE_CLEAR + air - knee_offset)
        if self.hip_w is not None:
            # 这个姿势下 HipsY=0 时胯骨本来有多高，把差值补到查表里
            hip_y += self.hip_table_mid - float(np.array(self._hip_features(out)) @ self.hip_w)
        hip_y += float(getattr(retargeter, '_wfloor', 0.0))  # 客户端量到的真实地面（台阶、斜坡）
        return float(np.interp(hip_y, self.hips_y, self.hips_y_value))


def _rotate(v, axis, angle):
    """v 绕单位向量 axis 转 angle 弧度。"""
    c, s = math.cos(angle), math.sin(angle)
    return c * v + s * np.cross(axis, v) + (1 - c) * float(axis @ v) * axis


_cache = {}


def get():
    """环境变量 RETARGET_ARM_CALIB 指向表；旁边的 rest_pose.json 是原始动作站立时的朝向。没有就不用表。
    服务器启动时先调一次，换了表要重启服务器。"""
    path = os.environ.get('RETARGET_ARM_CALIB', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'arm_calib.json'))
    if path == '0' or not os.path.exists(path):
        return None
    if path not in _cache:
        with open(os.path.join(os.path.dirname(path), 'rest_pose.json'), encoding='utf-8') as f:
            _cache[path] = ArmCalib(path, json.load(f))
    return _cache[path]
