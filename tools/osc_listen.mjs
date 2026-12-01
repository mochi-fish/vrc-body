// SPDX-License-Identifier: AGPL-3.0-only
// 冒充 VRChat 听 OSC 端口（默认 9000），看桥发了什么：每个参数每秒几条、相邻两条的跳变有多大。VRChat 开着时别用（端口被占）。
// 用法：node osc_listen.mjs <秒数> [端口]
import dgram from 'node:dgram'

const seconds = Number(process.argv[2] || 10)
const port = Number(process.argv[3] || 9000)
const sock = dgram.createSocket('udp4')
const series = new Map()
const t0 = Date.now()

function readString(buf, at) {
  const end = buf.indexOf(0, at)
  const s = buf.toString('utf8', at, end)
  return [s, (end + 4) & ~3]
}

sock.on('message', (buf) => {
  const [addr, a1] = readString(buf, 0)
  const [tags, a2] = readString(buf, a1)
  if (!addr.startsWith('/avatar/parameters/FBT/') || tags !== ',f') return
  const v = buf.readFloatBE(a2)
  const key = addr.slice('/avatar/parameters/FBT/'.length)
  if (!series.has(key)) series.set(key, [])
  series.get(key).push([Date.now() - t0, v])
})
sock.bind(port, '127.0.0.1')
setTimeout(() => {
  sock.close()
  const rows = []
  for (const [k, s] of series) {
    const moving = s.filter(([t]) => t > 3000)
    const steps = moving.slice(1).map(([, v], i) => Math.abs(v - moving[i][1]))
    const acc = moving.slice(2).map(([, v], i) => Math.abs(v - 2 * moving[i + 1][1] + moving[i][1]))
    rows.push([k, (s.length / seconds).toFixed(1), Math.max(0, ...steps).toFixed(3), (acc.reduce((a, b) => a + b, 0) / Math.max(1, acc.length)).toFixed(4)])
  }
  rows.sort((a, b) => Number(b[2]) - Number(a[2]))
  console.log('param  msgs/s  biggest step  mean |2nd diff|')
  for (const r of rows.slice(0, 10)) console.log(r.join('  '))
  console.log('params seen', rows.length)
}, seconds * 1000)
