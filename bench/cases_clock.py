# SPDX-License-Identifier: AGPL-3.0-only
# 在假时钟里跑真的 Body：平滑滤波把动作改了多少、走的路程对不对、看门狗和聊天框和闭麦的规矩守没守住。每次结果都一样。
import math
import random

import numpy as np

import vrc_body
from harness import group, quality, rules
from vclock import play

PRE = vrc_body.PREFIX
ENABLE, POSE, WALK = PRE + 'Enable', PRE + vrc_body.PARAMS[0], '/input/Vertical'
TICK = 1.1 / 60  # 最多晚这么久：动作只在一拍一拍上生效
# 下面的秒数、速度都照 docs/protocol.md 和 VRChat 的规矩写死，不从 vrc_body 里拿：拿了的话，谁把 3 秒改成 30 秒这里也看不出来


# ---- 平滑 ----
def curves(seed):
    """每个参数一条平滑的曲线（四个正弦叠起来，0.2 到 2.5 Hz，越快幅度越小），返回 f(t) -> [时间, 参数]。"""
    rng = np.random.default_rng(seed)
    n = len(vrc_body.PARAMS)
    freq = np.stack([rng.uniform(lo, hi, n) for lo, hi in ((0.2, 0.5), (0.5, 1.0), (1.0, 1.8), (1.8, 2.5))])
    amp = np.array([0.35, 0.2, 0.1, 0.06])[:, None]
    phase = rng.uniform(0, 2 * math.pi, (4, n))
    return lambda t: (amp * np.sin(2 * math.pi * freq * np.asarray(t)[..., None, None] + phase)).sum(-2)


def arrivals(n, fps, uneven):
    """每一帧几点到。uneven：平时晚 0 到 12 毫秒，每隔几秒卡一下 80 到 150 毫秒，后面的跟着一起到。"""
    t = np.arange(n) / fps
    if not uneven:
        return t
    rng = np.random.default_rng(5)
    late = rng.uniform(0, 0.012, n) + np.where(rng.random(n) < 0.015, rng.uniform(0.08, 0.15, n), 0.0)
    return np.maximum.accumulate(t + late)


def smoothness(fps, secs, uneven):
    """和 tools/filter_sim.mjs 同一套算法：先找最合适的固定延迟，再算差多少、幅度剩多少、加速度是原来的几倍。
    那个脚本比的是照着写的几种滤波，这里量的是 vrc_body.py 真正发出来的。"""
    f = curves(11)
    n = int(secs * fps)
    due = arrivals(n, fps, uneven)
    frames = f(np.arange(n) / fps)

    async def script(st):
        await st.op(op='do', motion='waves')
        st.t0 = t0 = st.now()
        for i in range(n):
            await st.sleep(max(0.0, t0 + due[i] - st.now()))
            st.frame(dict(zip(vrc_body.PARAMS, map(float, frames[i]))))
    st = play(script, fps=fps, loco=0)
    y = np.stack([[v for _, v in st.sent(PRE + p)] for p in vrc_body.PARAMS], axis=1)
    t = np.array([x for x, _ in st.sent(POSE)]) - st.t0
    keep = t > 0.6  # 开头和滤波的热身不算
    t, y = t[keep], y[keep]
    lags = np.arange(0, 0.3, 0.005)
    rms = np.array([np.sqrt(((y - f(t - lag)) ** 2).mean()) for lag in lags])
    x = f(t - lags[rms.argmin()])

    def shake(v):
        speed = np.diff(v, axis=0) / np.diff(t)[:, None]
        return np.abs(np.diff(speed, axis=0) / np.diff(t)[1:, None]).mean()
    return rms.min() * 100 / 2, 100 * (y.std(0) / x.std(0)).mean(), 100 * (shake(y) / shake(x) - 1)  # 参数满程是 -1 到 1


@group('motion.error', 'motion.amplitude', 'motion.shake')
def smoothing(ctx):
    secs = ctx.pick(6, 20, 120)
    out = []
    for fps, uneven in ((30, False), (30, True), (20, False)):  # Kimodo 30 帧，ARDY 20 帧
        err, amp, shake = smoothness(fps, secs, uneven)
        p = {'fps': fps, 'arrival': 'uneven' if uneven else 'even', 'seconds': secs}
        n = int(secs * fps)
        out.append(quality('motion.error', '去掉固定延迟后，姿势和原动作差多少（占参数满程）', '%', err, n, 2 if uneven else 0.6, better='lower', **p))
        out.append(quality('motion.shake', '比原动作多抖多少（加速度）', '%', shake, n, 60 if uneven else 40, better='lower', **p))
        if not uneven:
            out.append(quality('motion.amplitude', '动作幅度还剩多少，少了看着没力气', '%', amp, n, 97, **p))
    return out


# ---- 走路 ----
@group('loco.distance')
def walking(ctx):
    """走（或转）几秒再停下。按发出去的输入算走了多远：走满是 2 米每秒，跑满是 4，转满是 1.8 弧度每秒，和动作里的比。"""
    secs = ctx.pick(3, 6, 20)
    out = []
    # 挪步那一档天生不准：输入小于 0.3 VRChat 不动，身体把它抬到 0.3
    for pace, key, addr, speed, floor in (('shuffle', '_vfwd', WALK, 0.4, 60), ('stroll', '_vfwd', WALK, 0.7, 10), ('walk', '_vfwd', WALK, 1.4, 10), ('run', '_vfwd', WALK, 3.2, 10),
                                          ('sidestep', '_vside', '/input/Horizontal', 1.0, 10), ('turn', '_vyaw', '/input/LookHorizontal', 1.0, 10)):
        async def script(st, key=key, speed=speed):
            await st.op(op='do', motion='walks')
            for i in range(int((secs + 2) * 30)):  # 走完再站 2 秒，让余下的步子走完
                st.frame({'HipsY': 0.0, key: speed if i < secs * 30 else 0.0})
                await st.sleep(1 / 30)
        st = play(script)
        push, run = np.array(st.sent(addr)), np.array(st.sent('/input/Run'))
        if key == '_vyaw':
            rate = push[:, 1] * 1.8
        else:
            rate = np.where(np.abs(push[:, 1]) < 0.3, 0.0, push[:, 1]) * np.where(run[:, 1] > 0, 4.0, 2.0)
        went = (rate[:-1] * np.diff(push[:, 0])).sum()
        out.append(quality('loco.distance', '在世界里走的路程（转的角度）和动作里的差多少，差多了脚底打滑', '%', 100 * abs(went / (speed * secs) - 1), int(secs * 30), floor,
                           better='lower', pace=pace, speed=speed, seconds=secs))
    return out


# ---- 挂着不动 ----
@group('body.idle_turns')
def idling(ctx):
    """没在摆姿势的时候，事件循环每秒转几圈。读 CPU 要看机器脸色，圈数每回都一样，能卡 CI。"""
    secs = ctx.pick(5, 20, 60)
    out = []

    async def rest(st, state):
        turns, t = st.turns(), st.now()
        await st.sleep(secs)
        out.append(quality('body.idle_turns', '没在摆姿势时事件循环每秒转几圈。一拍两圈（到点、接着往下跑）就够，多了是在空转，白占 CPU', '圈', (st.turns() - turns) / (st.now() - t), secs, 150,
                           better='lower', state=state, seconds=secs))

    async def script(st):
        await rest(st, 'never')  # 起来以后还没动过
        await st.op(op='do', motion='waves')
        await stream(st, 2)
        await st.op(op='free')
        await rest(st, 'freed')
    play(script)
    return out


# ---- 规矩：看门狗、聊天框、闭麦 ----
async def stream(st, secs, **params):
    """每秒 30 帧地给，给 secs 秒。返回最后一帧的时间。"""
    for i in range(round(secs * 30)):
        await st.sleep(1 / 30)
        st.frame({'HipsY': 0.1, **params})
        last = st.now()
    return last


def within(t, start, secs):
    """头一个正好在 start 之后 secs 秒，晚也晚不过一拍。"""
    return bool(t) and -1e-6 <= t[0] - start - secs <= TICK


@group('watchdog.rules')
def watchdog(ctx):
    checks = []

    async def stall(st):
        await st.op(op='do', motion='walks')
        last = await stream(st, 4, _vfwd=1.5)
        await st.sleep(7)  # 3 秒交还，再过 3 秒重连
        ons = [t for t, v in st.sent(ENABLE) if v is True and t < last]
        zero = [t for t, v in st.sent(WALK, last) if v == 0.0]
        off = [t for t, v in st.sent(ENABLE, last) if v is False]
        gone = off[0] if off else math.inf
        checks.extend([
            ('驱动着的时候开关每秒补一次', len(ons) >= 4 and max(np.diff(ons)) < 1.0 + TICK),
            ('0.5 秒没新帧就停步，不早也不晚', within(zero, last, 0.5)),
            ('停步以后姿势还留着，到 3 秒才交还', within(off, last, 3) and st.sent(POSE, gone - 2 * TICK) != []),
            ('交还后不再发姿势、不再补开关', not st.sent(POSE, gone + 1e-6) and not [1 for t, v in st.sent(ENABLE, gone) if v is True]),
            ('告诉桥是卡住了，并且断开重连一次', bool(st.said('doing', last, reason='stall')) and st.links == 2),
        ])
    play(stall)

    async def hiccup(st):
        await st.op(op='do', motion='walks')
        a = await stream(st, 3, _vfwd=1.5)
        await st.sleep(0.4)
        b = await stream(st, 1, _vfwd=1.5)
        checks.append(('只卡 0.4 秒：脚步不断', min((v for t, v in st.sent(WALK, a) if t < b), default=0) > 0.5))
        await st.sleep(2.7)
        await stream(st, 3, _vfwd=1.5)
        checks.append(('卡 2.7 秒又好了：身体没交还，接着走', not st.said('doing', a, free=True) and st.sent(WALK)[-1][1] > 0.5))
    play(hiccup)

    async def slow_start(st):
        t = st.now()
        await st.op(op='do', motion='walks')
        await st.sleep(11)
        checks.append(('第一段要生成很久：等满 10 秒才交还', within(st.said('doing', t, reason='stall'), t, 10)))
    play(slow_start)

    async def server_gone(st):
        await st.op(op='do', motion='walks')
        await stream(st, 2, _vfwd=1.5)
        t = st.now()
        st.hang_up()
        await st.sleep(4)
        checks.extend([
            ('动作服务器断了：马上交还、停步', within([x for x, v in st.sent(ENABLE, t) if v is False], t, 0) and st.sent(WALK)[-1][1] == 0.0),
            ('3 秒后重连，但不自己接着动', st.links == 2 and not st.sent(POSE, t + TICK)),
        ])
    play(server_gone)

    async def timed(st):
        t = st.now()
        await st.op(op='do', motion='waves', seconds=2)
        await stream(st, 3)
        checks.append(('说好做 2 秒，到点就让服务器回站姿', within([x for x, m in st.asked if m['type'] == 'stop'], t, 2)))
        await st.op(op='free')
        await stream(st, 0.5)  # 交还以后服务器还在发的旧帧，都不该留下
        await st.sleep(0.1)
        t = st.now()
        await st.op(op='do', motion='waves')
        await stream(st, 1, HipsY=-0.5)
        hips = st.sent(PRE + 'HipsY', t)
        checks.append(('交还后再动：第一个姿势就是新动作的，不先放一段旧的', bool(hips) and all(v == -0.5 for _, v in hips)))
    play(timed)
    return [rules('watchdog.rules', '看门狗的规矩：该停的时候停，不该停的时候不停', checks)]


@group('chatbox.pacing')
def chatbox(ctx):
    rng = random.Random(3)
    lines = [(f'第 {i} 句，{"长" * rng.randint(0, 40)}', rng.choice([None, 0.5, 1.5, 2.0, 3.5])) for i in range(ctx.pick(10, 40, 200))]

    async def script(st):
        for i, (text, gap) in enumerate(lines):
            await st.op(op='chatbox', id=i, text=text, gap=gap)  # 一口气全塞进来
        await st.sleep(4.0 * len(lines))
    st = play(script)
    sent = st.sent('/chatbox/input')
    checks = [('一句不多一句不少', len(sent) == len(lines))]
    for i, ((t, v), (text, gap)) in enumerate(zip(sent, lines)):
        wait = max(1.5, gap or 0)
        on_time = i + 1 == len(sent) or within([sent[i + 1][0]], t, wait)
        checks.append((f'第 {i} 句：原文、按顺序、隔够 {wait} 秒再发下一句', v == [text, True, False] and on_time))
    return [rules('chatbox.pacing', '聊天框排队：原文、不乱序、不抢着发（发太快 VRChat 会吞）', checks)]


@group('mute.rules')
def mute(ctx):
    checks = []

    def case(name, muted, answers, want_presses, want_report):
        async def script(st):
            if muted is not None:
                st.body.on_mute('/avatar/parameters/MuteSelf', muted)
            t = st.now()
            await st.op(op='mute')
            for _ in range(70):
                await st.sleep(0.1)
                if answers and st.sent('/input/Voice', t):
                    st.body.on_mute('/avatar/parameters/MuteSelf', True)
            presses = [v for _, v in st.sent('/input/Voice', t)]
            report = [kw['muted'] for x, e, kw in st.events if e == 'mute' and x >= t and 'reported' not in kw]
            checks.append((name, presses == want_presses and report == [want_report]))
        play(script)
    case('麦开着：按一下，静音了才说静音', False, True, [1, 0], True)
    case('麦开着、VRChat 没反应：不谎报静音，也不乱按第二下', False, False, [1, 0], False)
    case('已经静音：不碰（再按就打开了）', True, True, [], True)
    case('不知道开没开：不碰，老实说不知道', None, True, [], None)
    return [rules('mute.rules', '闭麦：该按才按，不会反而把麦打开', checks)]
