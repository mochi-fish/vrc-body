// SPDX-License-Identifier: AGPL-3.0-only
// 每段录的帧里，哪些参数顶到 ±1 了（顶到就是被钳住，动作被截断）。用法：node saturation.mjs <帧目录>
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
const dir = process.argv[2]
const total = new Map()
for (const f of readdirSync(dir).filter((x) => x.endsWith('.jsonl')).sort()) {
  const frames = readFileSync(join(dir, f), 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l))
  const stats = new Map()
  for (const fr of frames) {
    for (const [k, v] of Object.entries(fr.params)) {
      if (k.startsWith('_')) continue
      const s = stats.get(k) ?? { n: 0, hi: 0, lo: 0 }
      s.n += 1
      if (v >= 0.999) s.hi += 1
      if (v <= -0.999) s.lo += 1
      stats.set(k, s)
      const t = total.get(k) ?? { n: 0, hi: 0, lo: 0 }
      t.n += 1
      if (v >= 0.999) t.hi += 1
      if (v <= -0.999) t.lo += 1
      total.set(k, t)
    }
  }
  const hot = [...stats.entries()].map(([k, s]) => [k, Math.round(100 * s.hi / s.n), Math.round(100 * s.lo / s.n)]).filter(([, h, l]) => h + l >= 10)
  console.log(f.replace('.jsonl', ''), hot.map(([k, h, l]) => `${k}${h ? ` +${h}%` : ''}${l ? ` -${l}%` : ''}`).join('  '))
}
console.log('ALL', [...total.entries()].map(([k, s]) => [k, Math.round(100 * s.hi / s.n), Math.round(100 * s.lo / s.n)]).filter(([, h, l]) => h + l >= 3).sort((a, b) => (b[1] + b[2]) - (a[1] + a[2])).map(([k, h, l]) => `${k} +${h}/-${l}`).join('  '))
