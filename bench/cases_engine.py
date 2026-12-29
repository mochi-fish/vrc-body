# SPDX-License-Identifier: AGPL-3.0-only
# server/kimodo_engine.py 的排队和接缝：换动作要多等多久、会不会没帧可播而定住。
# 模型是假的：torch 和 kimodo 换成下面几十行 numpy，生成一段就睡一段固定的时间；KimodoEngine 本身（线程、排队、剪接、取消）是真的。
# 真模型在 GPU 上要多久、动作好不好看，这里量不到。
import contextlib
import sys
import time
from types import ModuleType, SimpleNamespace
from unittest import mock

import numpy as np

from harness import group, speed

IDLE = 'a person stands still'


class Tensor(np.ndarray):
    """kimodo_engine 在 torch 张量上用到的几个方法。"""
    def to(self, *_):
        return self
    detach = cpu = to

    def clone(self):
        return self.copy()

    def numpy(self):
        return np.asarray(self)


def tensor(x, **_):
    return np.asarray(x).view(Tensor)


class Model:
    """假模型：特征只有一维，写着这一帧是哪句提示生成的。生成 seconds 秒动作、走 steps 步要睡 rate * seconds * steps / 100 秒。"""
    def __init__(self, names, rate):
        self.names, self.rate = names, rate
        self.prompts = [IDLE]
        self.device, self.motion_rep, self.skeleton = 'cpu', self, SimpleNamespace(bone_order_names=names)
        self.text_encoder = lambda texts: (tensor(np.zeros((len(texts), 4, 8))), [4] * len(texts))

    def code(self, text):
        if text not in self.prompts:
            self.prompts.append(text)
        return float(self.prompts.index(text))

    def _generate(self, texts, n, steps, progress_bar, **_):
        due, step = time.perf_counter(), self.rate * n / 30 / 100
        for _ in progress_bar(range(steps)):
            due += step
            time.sleep(max(0.0, due - time.perf_counter()))
        return tensor(np.full((1, n, 1), self.code(texts[0])))

    def normalize(self, x):
        return x
    unnormalize = normalize

    def translate_2d(self, x, _):
        return x

    def create_conditions_from_constraints_batched(self, _, lengths, **__):
        n = int(lengths[0])
        return tensor(np.zeros((1, n, 1))), tensor(np.zeros((1, n, 1)))

    def inverse(self, feat, **_):
        b, n, _ = feat.shape
        root = np.zeros((b, n, 3))
        root[..., 0] = feat[..., 0]  # 是哪句提示，搭根节点的 x 带出来
        joints = np.zeros((b, n, len(self.names), 3))
        joints[..., 1] = 0.95  # 站着的高度：引擎靠它判断是不是躺着
        return {'posed_joints': tensor(joints), 'global_rot_mats': tensor(np.broadcast_to(np.eye(3), joints.shape + (3,))), 'root_positions': tensor(root),
                'smooth_root_pos': tensor(root), 'global_root_heading': tensor(np.broadcast_to([1.0, 0.0], (b, n, 2)))}


def fake_modules(make_model):
    def module(name, **attrs):
        m = ModuleType(name)
        m.__dict__.update(attrs)
        return name, m
    torch = dict(tensor=tensor, no_grad=contextlib.nullcontext, arange=lambda n, **_: tensor(np.arange(n)), linspace=lambda a, b, n, **_: tensor(np.linspace(a, b, n)),
                 cat=lambda parts, dim: np.concatenate(parts, dim).view(Tensor))
    return dict([
        module('torch', **torch), module('kimodo'), module('kimodo.model'), module('kimodo.model.llm2vec'), module('kimodo.motion_rep'),
        module('kimodo.model.llm2vec.llm2vec_wrapper', LLM2VecEncoder=lambda **_: None),
        module('kimodo.model.load_model', load_model=make_model),
        module('kimodo.sanitize', sanitize_texts=lambda texts: texts),
        module('kimodo.constraints', FullBodyConstraintSet=lambda *_, **__: None, EndEffectorConstraintSet=lambda *_, **__: None),
        module('kimodo.motion_rep.feature_utils', compute_heading_angle=lambda joints, _: tensor(np.zeros(joints.shape[:2])), length_to_mask=lambda n: n),
    ])


class Player:
    """像动作服务器那样每秒取 30 帧。"""
    def __init__(self, engine):
        self.engine, self.due = engine, time.perf_counter()
        self.last = 0.0

    def frame(self):
        self.due += 1 / 30
        time.sleep(max(0.0, self.due - time.perf_counter()))
        self.last = float(self.engine.next_frame()['root_pos'][0])
        return time.perf_counter()

    def play(self, seconds):
        for _ in range(int(seconds * 30)):
            self.frame()


@group('engine.extra_wait', 'engine.frozen')
def scheduling(ctx):
    # 引擎没测过机器时按「100 步、一秒动作要 0.7 秒」估，默认就照它这个数来
    rate, switches, hold = ctx.pick((0.05, 2, 0.5), (0.7, 3, 5), (0.7, 10, 15))
    with mock.patch.dict(sys.modules, fake_modules(lambda *_, **__: Model(names, rate))), contextlib.redirect_stdout(sys.stderr):
        import kimodo_engine
        names = sorted(set(kimodo_engine.DIRECT.values()))
        engine = kimodo_engine.KimodoEngine()
        player = Player(engine)
        player.play(1)
        extra = []
        for k in range(switches):
            text = f'a person does move {k}'
            t = time.perf_counter()
            engine.set_prompt(text)
            code, before = engine.model.code(text), player.last
            while True:
                now = player.frame()
                if abs(player.last - code) < abs(player.last - before):  # 接缝淡入过半，看得出换了
                    break
                if now - t > 60:
                    raise RuntimeError(f'60 秒了还没换到「{text}」')
            took = next(dt for prompt, _, _, dt in engine.gen_log if prompt == text)  # 换过去的那一段，不是后面接着做的
            extra.append((now - t - took) * 1000)
            player.play(hold)  # 一直做这个动作：中间要接上好几段
        with engine._cv:
            engine._resetting = True  # 后台线程没有关法，让它别再生成了
    p = {'model_s_per_s': rate, 'hold': hold}
    return [
        speed('engine.extra_wait', '换动作时，除了模型生成的时间还多等多久（引擎排队和接缝）', 'ms', extra, noise=100.0, **p),
        speed('engine.frozen', '没有新帧可播、姿势定住的帧占多少', '%', value=100.0 * engine.stalls / engine._served, n=engine._served, noise=1.0, **p),
    ]
