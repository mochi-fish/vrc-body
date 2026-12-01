// SPDX-License-Identifier: AGPL-3.0-only
// 不进 Unity，比两种桥的平滑：幅度保留多少、去掉固定延迟后还差多少、加速度有多大（抖）。
// 用法：node filter_sim.mjs <帧目录>。读 jsonl 里的 params，按 54.5 Hz 模拟发送。
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

const dir = process.argv[2]
const FPS = 20
const HZ = 54.5
const NAMES = ['LArmUp', 'LArmFB', 'LElbow', 'RArmUp', 'RArmFB', 'RElbow', 'LLegFB', 'LKnee', 'RLegFB', 'RKnee', 'SpineFB', 'HipsY']

const ideal = (x, t) => {
  const p = Math.max(0, Math.min(x.length - 1, t * FPS))
  const i = Math.min(x.length - 2, Math.floor(p))
  return x[i] + (x[i + 1] - x[i]) * (p - i)
}

function expo(x, tau) {
  const a = 1 - Math.exp(-1 / HZ / tau)
  let cur = x[0]
  const out = []
  for (let k = 0; k < (x.length / FPS) * HZ; k++) {
    // 只拿得到已经到的帧
    const t = k / HZ
    cur += (x[Math.min(x.length - 1, Math.floor(t * FPS))] - cur) * a
    out.push(cur)
  }
  return out
}

function interp(x, delayFrames, tau) {
  const a = 1 - Math.exp(-1 / HZ / tau)
  let cur = x[0]
  const out = []
  for (let k = 0; k < (x.length / FPS) * HZ; k++) {
    const t = k / HZ - delayFrames / FPS
    cur += (ideal(x, Math.max(0, t)) - cur) * a
    out.push(cur)
  }
  return out
}

function score(x, y) {
  // 找最合适的固定延迟，再算差；幅度比用标准差
  let best = Infinity
  let bestLag = 0
  for (let lag = 0; lag < 0.3; lag += 0.005) {
    let e = 0
    let n = 0
    for (let k = 30; k < y.length; k++) {
      const d = y[k] - ideal(x, k / HZ - lag)
      e += d * d
      n++
    }
    e = Math.sqrt(e / n)
    if (e < best) { best = e; bestLag = lag }
  }
  const std = (v) => {
    const m = v.reduce((a, b) => a + b, 0) / v.length
    return Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / v.length)
  }
  let acc = 0
  for (let k = 2; k < y.length; k++) acc += Math.abs(y[k] - 2 * y[k - 1] + y[k - 2]) * HZ * HZ
  const ideal20 = Array.from({ length: y.length }, (_, k) => ideal(x, k / HZ))
  return { rms: best, lag: bestLag, amp: std(y) / Math.max(1e-6, std(ideal20)), acc: acc / y.length }
}

const variants = { 'expo .07': (x) => expo(x, 0.07), 'interp 1.5f .02': (x) => interp(x, 1.5, 0.02), 'interp 1.5f .04': (x) => interp(x, 1.5, 0.04) }
const totals = {}
for (const fn of readdirSync(dir).filter((f) => f.endsWith('.jsonl')).sort()) {
  const frames = readFileSync(join(dir, fn), 'utf8').trim().split('\n').map((l) => JSON.parse(l).params)
  const row = {}
  for (const [name, fun] of Object.entries(variants)) {
    const rs = NAMES.map((p) => score(frames.map((f) => f[p]), fun(frames.map((f) => f[p]))))
    const avg = (k) => rs.reduce((a, r) => a + r[k], 0) / rs.length
    row[name] = `amp ${avg('amp').toFixed(2)} lag ${(avg('lag') * 1000).toFixed(0)}ms rms ${avg('rms').toFixed(4)} acc ${avg('acc').toFixed(1)}`
    const t = (totals[name] ??= { amp: 0, lag: 0, rms: 0, acc: 0, n: 0 })
    t.amp += avg('amp'); t.lag += avg('lag'); t.rms += avg('rms'); t.acc += avg('acc'); t.n++
  }
  console.log(fn.replace('.jsonl', '').padEnd(14), Object.values(row).join('  |  '))
}
for (const [name, t] of Object.entries(totals)) console.log(name.padEnd(16), `amp ${(t.amp / t.n).toFixed(3)} lag ${(t.lag / t.n * 1000).toFixed(0)}ms rms ${(t.rms / t.n).toFixed(4)} acc ${(t.acc / t.n).toFixed(1)}`)
