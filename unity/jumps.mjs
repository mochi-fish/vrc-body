// SPDX-License-Identifier: AGPL-3.0-only
// 查参数跳变：相邻两帧变化最大的参数。查表一旦翻到另一解，这里会很明显。用法：node jumps.mjs <帧目录> [阈值，默认 0.25]
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
const dir = process.argv[2]
const limit = Number(process.argv[3] ?? 0.25)
for (const f of readdirSync(dir).filter((x) => x.endsWith('.jsonl')).sort()) {
  const frames = readFileSync(join(dir, f), 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l).params)
  const worst = new Map()
  let count = 0
  for (let i = 1; i < frames.length; i++) {
    for (const k of Object.keys(frames[i])) {
      if (k.startsWith('_')) continue
      const d = Math.abs(frames[i][k] - frames[i - 1][k])
      if (d > limit) count += 1
      if (!worst.has(k) || d > worst.get(k)[0]) worst.set(k, [d, i])
    }
  }
  const top = [...worst.entries()].sort((a, b) => b[1][0] - a[1][0]).slice(0, 4).map(([k, [d, i]]) => `${k} ${d.toFixed(2)}@${i}`)
  console.log(f.replace('.jsonl', '').padEnd(14), 'over', limit, ':', String(count).padStart(3), ' worst:', top.join('  '))
}
