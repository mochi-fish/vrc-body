// SPDX-License-Identifier: AGPL-3.0-only
// 把 bone-error.txt 收成一张短表：每段动作的总分，以及几组骨头的平均。用法：node summary.mjs <bone-error.txt>...
import { existsSync, readFileSync } from 'node:fs'

const groups = {
  arm: ['R.upperarm', 'R.forearm', 'L.upperarm', 'L.forearm'],
  torso: ['o.hips', 'o.chest'],
  head: ['o.head'],
  thigh: ['o.R.thigh', 'o.L.thigh'],
  shin: ['o.R.shin', 'o.L.shin'],
  foot: ['o.R.foot', 'o.L.foot'],
  hand: ['R.hand', 'L.hand'],
}
const rows = []
for (const file of process.argv.slice(2)) {
  if (!existsSync(file)) { console.log('missing', file); continue }
  for (const line of readFileSync(file, 'utf8').trim().split('\n')) {
    const name = line.split(' ')[0]
    const get = (k) => {
      const m = new RegExp(`(?:^| )${k.replace(/\./g, '\\.')}=(-?[0-9.]+)(?:/(-?[0-9.]+))?`).exec(line)
      return m ? [Number(m[1]), Number(m[2] ?? 'NaN')] : [NaN, NaN]
    }
    const row = { name, mean: get('mean')[0], 'o.mean': get('o.mean')[0], 'o.p95': get('o.p95')[0] }
    for (const [g, keys] of Object.entries(groups)) {
      const v = keys.map(get)
      row[g] = `${(v.reduce((a, x) => a + x[0], 0) / v.length).toFixed(1)}/${Math.max(...v.map((x) => x[1])).toFixed(0)}`
    }
    row.wrist = /wrist=([0-9./]+)/.exec(line)?.[1] ?? '-'
    row.clip = /headClip=([0-9.%/]+)/.exec(line)?.[1] ?? '-'
    row.floor = /floor=(\S+)/.exec(line)?.[1] ?? '-'
    rows.push(row)
  }
}
const cols = Object.keys(rows[0] ?? {})
console.log(cols.join('\t'))
for (const r of rows) console.log(cols.map((c) => r[c]).join('\t'))
const avg = (k) => (rows.reduce((a, r) => a + Number(r[k]), 0) / rows.length).toFixed(2)
const part = (k) => (rows.reduce((a, r) => a + parseFloat(r[k]), 0) / rows.length).toFixed(1)
console.log('AVG\t' + avg('mean') + '\t' + avg('o.mean') + '\t' + avg('o.p95') + '\t' + Object.keys(groups).map(part).join('\t') + '\t' + part('wrist'))
