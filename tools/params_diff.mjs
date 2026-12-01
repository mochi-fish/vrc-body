// SPDX-License-Identifier: AGPL-3.0-only
// 两份帧的参数差多少：核对两台机器（比如本机 WSL 和远端 GPU 机）算的是否一致。用法：node params_diff.mjs <帧目录 A> <帧目录 B>
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
const [a, b] = process.argv.slice(2)
const worst = {}
for (const fn of readdirSync(a).filter((f) => f.endsWith('.jsonl'))) {
  const A = readFileSync(join(a, fn), 'utf8').trim().split('\n').map((l) => JSON.parse(l).params)
  const B = readFileSync(join(b, fn), 'utf8').trim().split('\n').map((l) => JSON.parse(l).params)
  for (let i = 0; i < Math.min(A.length, B.length); i++) {
    for (const k of Object.keys(A[i])) {
      if (k.startsWith('_') || !(k in B[i])) continue
      const d = Math.abs(A[i][k] - B[i][k])
      if (!(k in worst) || d > worst[k][0]) worst[k] = [d, fn, i]
    }
  }
}
const rows = Object.entries(worst).sort((x, y) => y[1][0] - x[1][0])
console.log(rows.slice(0, 12).map(([k, [d, f, i]]) => `${k} ${d.toFixed(4)} (${f} #${i})`).join('\n'))
console.log('params under 0.001:', rows.filter(([, [d]]) => d < 0.001).length, 'of', rows.length)
