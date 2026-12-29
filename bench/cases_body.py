# SPDX-License-Identifier: AGPL-3.0-only
# 真起身体进程，对着假动作服务器和 OSC 接收端量：动得顺不顺、反应多快、占多少 CPU、出事多久把身体交还。
import contextlib
import math
import random
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import vrc_body
from harness import group, quality, speed
from live import ENABLE, POSE, WALK, Rig, first

CLOCK = 'HipsRoll'    # 这个参数匀速往上走，看它走到哪，就知道身上摆的是服务器的第几帧；别的参数是平滑的动作
CLOCK_FRAMES = 3600   # 走满要这么多帧，两分钟，一次跑分走不完
TICK_MS = 1000.0 / vrc_body.SEND_HZ


def moving(i):
    """一帧边走边动的参数。"""
    p = {name: 0.5 * math.sin(i * 0.11 + k) for k, name in enumerate(vrc_body.PARAMS)}
    p[CLOCK] = i / CLOCK_FRAMES
    p['_vfwd'] = 1.5
    return p


def until(msgs, addr, since, pred=lambda v: True):
    """从 since 到等来第一条满足条件的，多少毫秒。"""
    t = first(msgs, addr, since, pred)
    if t is None:
        raise RuntimeError(f'{addr} 一直没等到')
    return (t - since) * 1000


@group('body.send_rate', 'body.tick_jitter', 'body.late_ticks', 'body.frame_to_osc', 'body.cpu_moving', 'body.cpu_free', 'chatbox.first_word')
def playing(ctx):
    secs = ctx.pick(1.5, 15, 60)
    rest = ctx.pick(0.5, 4, 15)
    with Rig(moving) as rig:
        # 先量交还着的时候：她在 VRChat 里待着不动，这个进程一直开着
        time.sleep(0.5)
        c0, t0 = rig.body.cpu(), time.perf_counter()
        time.sleep(rest)
        idle = (rig.body.cpu(), time.perf_counter())
        rig.body.op(op='do', motion='walks forward')
        time.sleep(1.0)  # 热身：第一秒不算
        c1, t1 = rig.body.cpu(), time.perf_counter()
        said, end = [], t1 + secs
        while time.perf_counter() < end:
            # 间隔比身体的最小间隔 1.5 秒长一点，每条都赶上队列空着
            said.append((rig.body.op(op='chatbox', id=len(said), text=f'第 {len(said)} 句'), f'第 {len(said)} 句'))
            time.sleep(min(1.617, max(0.0, end - time.perf_counter())))
        busy = (rig.body.cpu(), time.perf_counter())
        time.sleep(0.2)
        msgs, sent = rig.sink.messages(), list(rig.server.sent)
    t2 = busy[1]
    ticks = np.array([t for t, a, _ in msgs if a == POSE and t1 <= t < t2])
    gaps = np.diff(ticks) * 1000
    # 每一拍摆的是第几帧，那一帧是什么时候发的，差多少就是晚了多少
    shown = np.array([(t, v * CLOCK_FRAMES) for t, a, v in msgs if a == vrc_body.PREFIX + CLOCK and t1 <= t < t2])
    lag = (shown[:, 0] - np.interp(shown[:, 1], [i for _, i in sent], [t for t, _ in sent])) * 1000
    words = [until(msgs, '/chatbox/input', t, lambda v, s=s: v == s) for t, s in said]
    p = {'fps': 30, 'seconds': secs}
    out = [
        speed('body.send_rate', '动的时候每秒摆几次姿势（目标 60）', 'Hz', value=len(gaps) / (ticks[-1] - ticks[0]), n=len(gaps), better='higher', noise=1.0, **p),
        speed('body.tick_jitter', '每一拍离 16.7 毫秒差多少', 'ms', np.abs(gaps - TICK_MS), noise=1.0, **p),
        speed('body.late_ticks', '迟到半拍以上的占多少，多了看着一顿一顿', '%', value=100.0 * np.mean(gaps > TICK_MS * 1.5), n=len(gaps), noise=1.0, **p),
        speed('body.frame_to_osc', '身上的姿势比服务器晚多少（含设计好的 1.5 帧缓冲和 20 毫秒平滑）', 'ms', lag, noise=5.0, **p),
        speed('chatbox.first_word', '桥发一句话，到头顶出字（前面没有排队的）', 'ms', words, noise=2.0, **p),
    ]
    if c0 is not None:  # 只在 Linux 和 Windows 上读得到
        out.append(speed('body.cpu_moving', '动的时候占一个核的多少', '%', value=100.0 * (busy[0] - c1) / (t2 - t1), n=1, noise=5.0, **p))
        out.append(speed('body.cpu_free', '身体交还着、什么都不做时占一个核的多少', '%', value=100.0 * (idle[0] - c0) / (idle[1] - t0), n=1, noise=5.0, seconds=rest))
    return out


@group('op.do_to_move', 'op.free_to_release')
def reacting(ctx):
    n = ctx.pick(3, 40, 200)
    rng = random.Random(7)
    with Rig(moving) as rig:
        times = []
        for _ in range(n + 1):
            do = rig.body.op(op='do', motion='waves')
            time.sleep(0.12 + 0.02 * rng.random())  # 随机一点，别总在同一个相位上发
            free = rig.body.op(op='free')
            time.sleep(0.06 + 0.02 * rng.random())
            times.append((do, free))
        msgs = rig.sink.messages()
    times = times[1:]  # 第一次算热身
    return [
        speed('op.do_to_move', '桥说「动」，到第一个姿势发出去（假服务器生成不花时间，量的只是我们这边）', 'ms', [until(msgs, POSE, a) for a, _ in times], noise=5.0),
        speed('op.free_to_release', '桥说「放手」，到身体交还给游戏', 'ms', [until(msgs, ENABLE, b, lambda v: v is False) for _, b in times], noise=2.0),
    ]


def fault(kind):
    """边走边出一次事。返回 (多久停步, 多久交还, 交还得干不干净)，时间是毫秒，一直没等到就是 None。"""
    with Rig(moving, **({'buffer': 1 << 16} if kind == 'game_hitch' else {})) as rig:  # 64 KB 是 Windows 的缺省
        rig.body.op(op='do', motion='walks forward')
        time.sleep(1.2)
        if kind == 'game_hitch':
            rig.sink.awake.clear()
            time.sleep(1.0)
            t0 = rig.body.op(op='free')
            time.sleep(0.1)
            rig.sink.awake.set()
            time.sleep(1.5)  # 驱动着的时候每秒补发一次；放手要是也补，这么久够补一次了
        elif kind == 'stall':
            rig.server.stalled = True
            time.sleep(0.05)
            t0 = rig.server.sent[-1][0]  # 看门狗从最后一帧算起
            rig.body.wait(lambda e: e.get('reason') == 'stall')
        elif kind in ('server_closed', 'server_killed'):
            t0 = time.perf_counter()
            rig.server.drop(politely=kind == 'server_closed')
            rig.body.wait(lambda e: e.get('reason') == 'server')
        else:
            t0 = time.perf_counter()
            rig.body.p.stdin.close()
            with contextlib.suppress(subprocess.TimeoutExpired):
                rig.body.p.wait(8)
        time.sleep(0.3)  # 交还以后还有没有多余的包
        msgs = [m for m in rig.sink.messages() if m[0] >= t0]
    stop = first(msgs, WALK, t0, lambda v: v == 0.0)
    back = first(msgs, ENABLE, t0, lambda v: v is False)
    walks = [v for _, a, v in msgs if a == WALK]
    clean = back is not None and walks[-1:] == [0.0] and not any(t > back and (a == POSE or (a == ENABLE and v is True)) for t, a, v in msgs)
    return tuple(None if t is None else (t - t0) * 1000 for t in (stop, back)) + (clean,)


@group('watchdog.stall_stop', 'watchdog.stall_release', 'watchdog.server_gone', 'watchdog.bridge_gone', 'watchdog.handback', 'watchdog.game_hitch')
def faults(ctx):
    rounds = ctx.pick(1, 4, 15)
    kinds = ['stall', 'server_closed', 'server_killed', 'bridge_gone', 'game_hitch'] * rounds
    with ThreadPoolExecutor(5) as pool:  # 大半时间在等 3 秒的看门狗，几个一起跑
        runs = list(zip(kinds, pool.map(fault, kinds)))

    def pick(col, *names):
        return [r[col] for k, r in runs if k in names and r[col] is not None]
    hitch, rest = pick(2, 'game_hitch'), pick(2, 'stall', 'server_closed', 'server_killed', 'bridge_gone')
    # 一次都没交还就没有时间可报，少的那一行由 watchdog.handback 说明
    times = [speed(id_, title, 'ms', took, noise=noise) for id_, title, took, noise in (
        ('watchdog.stall_stop', '动作服务器卡住不给帧，多久停下脚步（定的是 500 毫秒）', pick(0, 'stall'), 50.0),
        ('watchdog.stall_release', '动作服务器卡住不给帧，多久交还身体（定的是 3000 毫秒）', pick(1, 'stall'), 100.0),
        ('watchdog.server_gone', '动作服务器断开或被杀，多久交还身体', pick(1, 'server_closed', 'server_killed'), 20.0),
        ('watchdog.bridge_gone', '桥没了（stdin 断），多久交还身体', pick(1, 'bridge_gone'), 20.0)) if took]
    return times + [
        quality('watchdog.handback', '上面这些事出完，身体确实交还了：开关关掉、不再走、没有多余的姿势', '%',
                100.0 * sum(rest) / len(rest), len(rest), 100),
        # 现在是 0：交还的包只发一次，丢了不补。及格线先放在 0，补上以后改成 100
        quality('watchdog.game_hitch', '游戏卡住一秒没在收包，正好这时放手：缓过来以后身体有没有交还', '%', 100.0 * sum(hitch) / len(hitch), len(hitch), 0),
    ]
