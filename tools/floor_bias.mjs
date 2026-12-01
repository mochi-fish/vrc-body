// SPDX-License-Identifier: AGPL-3.0-only
// 站着时 avatar 的脚比该在的位置高多少：取几段基本不动脚的动作的中位数。输出一行 JSON，bias 由 finish_calib.sh 写进表的 floorBias。
// 用法：node floor_bias.mjs <渲染目录> <calib json>
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
const [dir, calib] = process.argv.slice(2)
const c = JSON.parse(readFileSync(calib, 'utf8'))
const values = []
for (const name of ['01-wave', '05-clap', '08-point']) {
  const rows = readFileSync(join(dir, `${name}.csv`), 'utf8').trim().split('\n').slice(1).map((l) => l.split(',').map(Number))
  for (const r of rows) values.push(r[1] - c.geom.lowest)
}
values.sort((a, b) => a - b)
console.log(JSON.stringify({ avatar: c.avatar, bias: +values[Math.floor(values.length / 2)].toFixed(4), p05: +values[Math.floor(values.length * 0.05)].toFixed(4), p95: +values[Math.floor(values.length * 0.95)].toFixed(4) }))
