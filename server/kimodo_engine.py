# SPDX-License-Identifier: AGPL-3.0-only
# Kimodo 当实时动作引擎，接口和 ProjectGabriel-Remastered 的 ArdyEngine 一样，服务器、重定向、桥都不用改。
# wsl/install-server.sh 把它拷进 Gabriel 的 motion_server/，在那个进程里跑。Kimodo 本身（Apache-2.0）和权重另装，见 README。
#
# Kimodo 一次生成一整段（最长 10 秒，30 fps），不能中途换提示。所以：
# - 一个后台线程生成，前台 next_frame 按服务器的节奏取帧，队列空了就停在最后一帧，不阻塞。
# - 每一段都接着上一段的最后 5 帧生成（Kimodo 自己多提示时就是这么接的：那 5 帧当约束，生成完再淡入淡出）。
# - 一直循环的提示每段生成 6 秒、只播前 4 秒，Kimodo 每段结尾都会收势，不剪会一下动一下停。
# - 换提示时把还没播的、排在接入点之后的帧扔掉，先生成一段短的、步数少的，反应快一点。
# 骨架从 SOMA30 换成 ARDY 的 Core-27：两边旋转约定一样（T-pose 为单位阵，y 向上，+x 是左，朝 +z），按名字对上，
# 少的几个点用 Core 自己的骨头偏移补出来。
import math
import os
import threading
import time
from collections import deque

# 权重缓存：HF_HOME 没设时放在 VRC_BODY_WSL_HOME/hf。文本编码器缺省和 ArdyEngine 用同一份（motion_server/text_encoders/llm2vec_nf4），
# 环境变量 KIMODO_TEXT_ENCODER 可以换。
R = os.path.expanduser(os.environ.get('VRC_BODY_WSL_HOME', '~/vrc-body'))
os.environ.setdefault('HF_HOME', os.path.join(R, 'hf'))
os.environ.setdefault('LOCAL_CACHE', 'true')  # 别每次加载都去问 Hugging Face

import numpy as np  # noqa: E402
import torch  # noqa: E402

K = 5  # 接续用的重叠帧数，和 Kimodo 的 num_transition_frames 一样
FPS = 30

# Core-27 下标 -> SOMA30 关节名（位置和全局旋转都原样拿）
DIRECT = {0: 'Hips', 1: 'Spine1', 2: 'Spine2', 4: 'Chest', 5: 'Neck1', 6: 'Head',
          7: 'RightShoulder', 8: 'RightArm', 9: 'RightForeArm', 10: 'RightHand', 12: 'RightHandThumbEnd',
          13: 'LeftShoulder', 14: 'LeftArm', 15: 'LeftForeArm', 16: 'LeftHand', 18: 'LeftHandThumbEnd',
          19: 'RightLeg', 20: 'RightShin', 21: 'RightFoot', 22: 'RightToeBase',
          23: 'LeftLeg', 24: 'LeftShin', 25: 'LeftFoot', 26: 'LeftToeBase'}
HAND_END = {11: ('RightHand', np.array([-0.0696, 0.0, 0.0])), 17: ('LeftHand', np.array([0.0696, 0.0, 0.0]))}
HIPS_UP = np.array([0.0, 0.0277, 0.0])  # Core 的胯部点在两个髋关节中点上方这么多，SOMA 的高 5 厘米

_SUBJECT_NOUNS = frozenset(('person', 'man', 'woman', 'boy', 'girl', 'guy', 'lady', 'kid', 'child', 'people',
                            'human', 'male', 'female', 'figure', 'character', 'dude'))
_SUBJECT_PRONOUNS = frozenset(('he', 'she', 'they', 'someone', 'somebody'))
_DETERMINERS = frozenset(('a', 'an', 'the', 'this', 'that', 'one'))


def has_subject(text):
    w = text.lower().split()
    if not w:
        return False
    if w[0] in _SUBJECT_PRONOUNS:
        return True
    if w[0] in _DETERMINERS:
        return any(x in _SUBJECT_NOUNS for x in w[1:3])
    return False


class _Cancelled(Exception):
    pass


def soma_to_core27(out, names):
    """out：motion_rep.inverse 的 SOMA30 结果（numpy，[T, ...]）。返回 Core-27 的五样东西，每帧一个 dict。"""
    idx = {n: i for i, n in enumerate(names)}
    P = np.asarray(out['posed_joints'], np.float64)
    Rm = np.asarray(out['global_rot_mats'], np.float64)
    T = P.shape[0]
    joints = np.empty((T, 27, 3))
    rot = np.empty((T, 27, 3, 3))
    for c, n in DIRECT.items():
        joints[:, c], rot[:, c] = P[:, idx[n]], Rm[:, idx[n]]
    joints[:, 3] = 0.5 * (P[:, idx['Spine2']] + P[:, idx['Chest']])
    rot[:, 3] = Rm[:, idx['Spine2']]
    for c, (n, off) in HAND_END.items():
        joints[:, c] = P[:, idx[n]] + Rm[:, idx[n]] @ off
        rot[:, c] = Rm[:, idx[n]]
    joints[:, 0] = 0.5 * (P[:, idx['RightLeg']] + P[:, idx['LeftLeg']]) + Rm[:, idx['Hips']] @ HIPS_UP
    h = np.asarray(out['global_root_heading'], np.float64)
    h = h / np.maximum(np.linalg.norm(h, axis=-1, keepdims=True), 1e-8)
    root = np.asarray(out['root_positions'], np.float64)
    smooth = np.asarray(out['smooth_root_pos'], np.float64)
    return [{'joints': joints[i].astype(np.float32), 'rotmats': rot[i].astype(np.float32), 'heading': h[i].astype(np.float32),
             'root_pos': root[i].astype(np.float32), 'smooth_root': smooth[i].astype(np.float32)} for i in range(T)]


class KimodoEngine:
    def __init__(self, model='kimodo', steps=None, hist_cap_s=None, device='cuda', **_):
        from kimodo.model.llm2vec.llm2vec_wrapper import LLM2VecEncoder
        from kimodo.model.load_model import load_model
        self.fps = FPS
        self.idle_prompt = 'a person stands still'
        self.recover_prompt = 'a person stands up'
        env = os.environ.get
        self.steps = int(env('KIMODO_STEPS', '100'))
        self.cut_steps = int(env('KIMODO_CUT_STEPS', '50'))
        self.clip_s = float(env('KIMODO_CLIP_S', '6'))
        self.loop_play_s = float(env('KIMODO_LOOP_PLAY_S', '4'))
        self.cut_s = float(env('KIMODO_CUT_S', '4'))
        self.idle_clip_s = float(env('KIMODO_IDLE_S', '8'))
        self.once_s = float(env('KIMODO_ONCE_S', '5'))
        self.refill_s = float(env('KIMODO_REFILL_S', '3.5'))
        self.gen_est = {}  # (步数, 秒数) -> 实测生成要多久，跑起来以后更新
        print('loading text encoder...', flush=True)
        enc = LLM2VecEncoder(base_model_name_or_path=os.environ.get('KIMODO_TEXT_ENCODER', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'text_encoders', 'llm2vec_nf4')), peft_model_name_or_path=None,
                             dtype='float16', llm_dim=4096, device=device)
        print('loading kimodo...', flush=True)
        self.model = load_model('Kimodo-SOMA-RP-v1.2', device=device, text_encoder=enc)
        self.device = self.model.device
        self.mr = self.model.motion_rep
        self.skel = self.model.skeleton
        self.names = list(self.skel.bone_order_names)
        missing = [n for n in list(DIRECT.values()) + ['RightLeg', 'LeftLeg'] if n not in self.names]
        if missing:
            raise RuntimeError(f'SOMA joints missing: {missing}')
        self._text = {}
        self._cv = threading.Condition()
        self._gen_lock = threading.Lock()  # Kimodo 采样时改模型上共用的扩散状态，同一时间只能有一个在生成
        self._resetting = False
        self._feat = None      # 未归一化的特征 [N, D]，和 _frames 一一对应
        self._frames = []      # Core-27 帧
        self._base = 0         # _frames[0] 的绝对帧号
        self._play = 0         # 下一帧要播的绝对帧号
        self._served = 0
        self._last = None
        self._epoch = 0
        self._loop_prompt = self.idle_prompt
        self._plan = deque()   # 播一次的段：(提示, 秒数)
        self._cut = None       # 等着插进来的段：(提示, 秒数, 步数, 接入点)
        self._loop_cut = None  # 正在循环的那一段从哪一帧起算（剪掉结尾用）
        self.stalls = 0
        self.gen_log = deque(maxlen=50)
        print('encoding idle prompt...', flush=True)
        for p in (self.idle_prompt, self.recover_prompt):
            self._encode(p)
        feat = self._gen(self.idle_prompt, self.idle_clip_s, self.steps, None, self._epoch)
        self._splice(feat, None, self._epoch, loop=True)
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()
        print(f'kimodo engine ready on {self.device}, fps={self.fps} steps={self.steps} cut_steps={self.cut_steps}', flush=True)

    # ---- 文字 ----
    def normalize_prompt(self, text):
        text = ' '.join(str(text).replace('.', ' ').replace('!', ' ').split())
        if not text:
            return self.idle_prompt
        if not has_subject(text):
            text = f'a person {text}'
        return text

    def _encode(self, text):
        from kimodo.sanitize import sanitize_texts
        t = sanitize_texts([text])[0]
        if t not in self._text:
            if len(self._text) > 64:
                self._text.clear()
            feat, length = self.model.text_encoder([t])
            feat = feat.to(self.device)
            mask = torch.arange(feat.shape[1], device=self.device)[None] < torch.tensor(length, device=self.device)[:, None]
            self._text[t] = (feat, mask)
        return (t,) + self._text[t]

    # ---- 生成 ----
    def _gen(self, prompt, seconds, steps, cond, epoch):
        """cond：None（从原点、朝 +z 开始）或接续用的 K 帧特征 [K, D]。返回新特征：有 cond 时前 K 帧已经和 cond 淡入淡出好了。"""
        from kimodo.constraints import EndEffectorConstraintSet, FullBodyConstraintSet
        from kimodo.motion_rep.feature_utils import compute_heading_angle, length_to_mask
        n = max(1, int(round(seconds * FPS)))
        text, tf, tm = self._encode(prompt)
        dev = self.device

        def hook(it):
            for x in it:
                if self._epoch != epoch:
                    raise _Cancelled()
                yield x

        t0 = time.perf_counter()
        with self._gen_lock, torch.no_grad():
            if cond is None:
                lengths = torch.tensor([n], device=dev)
                motion = self.model._generate([text], n, steps, pad_mask=length_to_mask(lengths),
                                              first_heading_angle=torch.tensor([0.0], device=dev), motion_mask=None,
                                              observed_motion=None, cfg_weight=[2.0, 2.0], text_feat=tf, text_pad_mask=tm,
                                              cfg_type=None, progress_bar=hook)
                feat = self.mr.unnormalize(motion)[0]
            else:
                latest = cond[None]
                last = self.mr.inverse(latest, is_normalized=False, return_numpy=False)
                sr2 = last['smooth_root_pos'][..., [0, 2]]
                idx = torch.arange(K)
                cons = [[FullBodyConstraintSet(self.skel, idx, last['posed_joints'][0], last['global_rot_mats'][0], sr2[0]),
                         EndEffectorConstraintSet(self.skel, idx, last['posed_joints'][0], last['global_rot_mats'][0], sr2[0],
                                                  joint_names=['LeftHand', 'RightHand', 'LeftFoot', 'RightFoot'])]]
                obs_t, mask_t = self.mr.create_conditions_from_constraints_batched(cons, torch.tensor([K], device=dev), to_normalize=False, device=dev)
                obs_b, mask_b = self.mr.create_conditions_from_constraints_batched([], torch.tensor([n], device=dev), to_normalize=False, device=dev)
                obs = torch.cat([obs_t, obs_b], 1)
                mask = torch.cat([mask_t, mask_b], 1)
                o = sr2[:, 0]
                obs = self.mr.translate_2d(obs, -o) * mask
                heading0 = compute_heading_angle(last['posed_joints'], self.skel)[:, 0]
                obs = self.mr.normalize(obs)
                lengths = torch.tensor([K + n], device=dev)
                motion = self.model._generate([text], K + n, steps, pad_mask=length_to_mask(lengths), first_heading_angle=heading0,
                                              motion_mask=mask, observed_motion=obs, cfg_weight=[2.0, 2.0], text_feat=tf,
                                              text_pad_mask=tm, cfg_type=None, progress_bar=hook)
                motion = self.mr.translate_2d(self.mr.unnormalize(motion), o)
                alpha = torch.linspace(1, 0, K, device=dev)[:, None]
                feat = torch.cat([latest[0] * alpha + (1 - alpha) * motion[0, :K], motion[0, K:]], 0)
        dt = time.perf_counter() - t0
        self.gen_log.append((prompt, seconds, steps, round(dt, 2)))
        key = (steps, round(seconds, 1))
        self.gen_est[key] = dt if key not in self.gen_est else 0.7 * self.gen_est[key] + 0.3 * dt
        return feat

    def _est(self, steps, seconds):
        """这一段大概要生成多久。没测过就按 100 步每秒动作 0.7 秒估。"""
        key = (steps, round(seconds, 1))
        if key in self.gen_est:
            return self.gen_est[key]
        return 0.7 * seconds * steps / 100.0 + 0.2

    def _convert(self, feat):
        out = self.mr.inverse(feat[None], is_normalized=False, return_numpy=False)
        out = {k: v[0].detach().cpu().numpy() for k, v in out.items() if k in ('posed_joints', 'global_rot_mats', 'root_positions', 'smooth_root_pos', 'global_root_heading')}
        return soma_to_core27(out, self.names)

    def _splice(self, feat, join, epoch, loop):
        """feat：_gen 的结果。join：None（从头来）或接入点的绝对帧号（feat 的前 K 帧对应 join-K .. join-1）。"""
        frames = self._convert(feat)
        with self._cv:
            if epoch != self._epoch:
                return False
            if join is None:
                self._feat = feat
                self._frames = frames
                self._base = self._play
                start = self._play
            else:
                start = join - K
                if self._play > join:
                    return False  # 播过头了（生成太慢），这一段接不上，扔掉重来
                keep_from = max(start, self._play)
                cut = keep_from - self._base
                self._feat = torch.cat([self._feat[:cut], feat[keep_from - start:]], 0)
                self._frames = self._frames[:cut] + frames[keep_from - start:]
            # 这一段新内容从哪一帧开始（循环时按这个剪结尾）
            self._loop_cut = (start + K if join is not None else start) if loop else None
            drop = self._play - self._base - 2 * FPS  # 已经播完的留 2 秒，够接续用
            if drop > 0:
                self._feat = self._feat[drop:]
                self._frames = self._frames[drop:]
                self._base += drop
            self._cv.notify_all()
            return True

    def _end(self):
        return self._base + len(self._frames)

    def _next_job(self):
        """在锁里调。返回 (提示, 秒数, 步数, 接入点, 循环吗) 或 None。"""
        if self._resetting or not self._frames:
            return None
        if self._cut is not None:
            job, self._cut = self._cut, None
            return job
        end = self._end()
        if self._plan:
            prompt, secs = self._plan[0]
            need = self._est(self.steps, secs)
        else:
            clip = self.idle_clip_s if self._loop_prompt == self.idle_prompt else self.clip_s
            need = self._est(self.steps, clip)
        # 剩下没播的不够生成下一段的时间（再留 1 秒）才开始生成
        if end - self._play >= max(self.refill_s, need + 1.0) * FPS:
            return None
        if self._plan:
            prompt, secs = self._plan.popleft()
            return (prompt, secs, self.steps, end, False)
        join = end
        if self._loop_cut is not None and self._loop_prompt != self.idle_prompt:
            # 只播这一段的前 loop_play_s 秒，后面收势的部分不要；来不及剪就接在末尾
            want = self._loop_cut + int(self.loop_play_s * FPS)
            margin = self._play + int((self._est(self.steps, clip) + 0.5) * FPS) + K
            join = min(end, max(want, margin))
        return (self._loop_prompt, clip, self.steps, join, True)

    def _run(self):
        while True:
            with self._cv:
                job = None
                while job is None:
                    job = self._next_job()
                    if job is None:
                        self._cv.wait(0.1)
                epoch = self._epoch
                prompt, secs, steps, join, loop = job
                cond = None
                if join is not None:
                    a = join - K - self._base
                    if a < 0 or join - self._base > len(self._frames):
                        join = self._end()
                        a = join - K - self._base
                    cond = self._feat[a:a + K].clone()
            try:
                feat = self._gen(prompt, secs, steps, cond, epoch)
            except _Cancelled:
                continue
            except Exception as e:  # 生成出错别让服务器停：记下来，等一下再试
                print(f'kimodo generate failed: {e!r}', flush=True)
                time.sleep(0.5)
                continue
            if not self._splice(feat, join, epoch, loop):
                with self._cv:
                    if epoch == self._epoch and self._cut is None and not loop:
                        self._plan.appendleft((prompt, secs))  # 播一次的段没接上，下一轮重来

    # ---- 服务器调用的接口 ----
    def _upright(self):
        f = self._last
        if f is None:
            return True
        return float(f['joints'][0][1]) > 0.75 and float(f['rotmats'][0][1][1]) > 0.7

    def _cut_in(self, first_prompt, first_secs, loop):
        """在锁里调：扔掉接入点之后的帧，排一个短段。"""
        self._epoch += 1
        join = self._play + int(math.ceil((self._est(self.cut_steps, first_secs) + 0.3) * FPS)) + K
        join = min(join, self._end())
        keep = join - self._base
        if keep < len(self._frames):
            self._frames = self._frames[:keep]
            self._feat = self._feat[:keep]
        self._cut = (first_prompt, first_secs, self.cut_steps, join, loop)
        self._cv.notify_all()

    def set_prompt(self, text, once=False):
        text = self.normalize_prompt(text)
        self._encode(text)
        with self._cv:
            self._plan.clear()
            if text == self.idle_prompt:
                self._loop_prompt = self.idle_prompt
                if not self._upright():
                    self._plan.append((self.idle_prompt, self.idle_clip_s))
                    self._cut_in(self.recover_prompt, 3.0, False)
                else:
                    self._cut_in(self.idle_prompt, self.cut_s, True)
            elif once:
                self._loop_prompt = self.idle_prompt
                self._cut_in(text, self.once_s, False)
            else:
                self._loop_prompt = text
                self._cut_in(text, self.cut_s, True)
        return text

    def set_sequence(self, steps, seconds_each=None, loop_last=False):
        items = []
        for s in steps:
            if isinstance(s, dict):
                items.append((self.normalize_prompt(s.get('prompt', '')), s.get('seconds')))
            else:
                items.append((self.normalize_prompt(s), None))
        if not items:
            return []
        for p, _ in items:
            self._encode(p)
        each = float(seconds_each) if seconds_each else self.once_s
        clamp = lambda x: max(1.5, min(10.0, float(x)))  # noqa: E731
        with self._cv:
            self._plan.clear()
            body = items[:-1] if loop_last else items
            for p, secs in body[1:] if body else []:
                self._plan.append((p, clamp(secs or each)))
            self._loop_prompt = items[-1][0] if loop_last else self.idle_prompt
            if body:
                first, secs = body[0]
                self._cut_in(first, clamp(secs or each), False)
            else:
                self._cut_in(items[-1][0], self.cut_s, True)
        return [p for p, _ in items]

    def reset(self):
        with self._cv:
            self._epoch += 1
            epoch = self._epoch
            self._resetting = True
            self._plan.clear()
            self._cut = None
            self._loop_prompt = self.idle_prompt
        try:
            feat = self._gen(self.idle_prompt, self.idle_clip_s, self.steps, None, epoch)
            with self._cv:
                self._play = 0
                self._base = 0
                self._last = None
            self._splice(feat, None, epoch, loop=True)
        finally:
            with self._cv:
                self._resetting = False
                self._cv.notify_all()

    def next_frame(self):
        with self._cv:
            while not self._frames:
                self._cv.wait(0.05)
            i = self._play - self._base
            if 0 <= i < len(self._frames):
                f = self._frames[i]
                self._play += 1
                self._last = f
                self._cv.notify_all()
            else:
                self.stalls += 1
                f = self._last if self._last is not None else self._frames[-1]
            self._served += 1
            return dict(f, t=self._served - 1)
