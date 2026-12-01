// SPDX-License-Identifier: AGPL-3.0-only
// 听 VRChat 发回来的 OSC（默认 9001）：当前 avatar、FBT 参数有没有回显、动没动。只打印统计，不发东西。
// 用法：node osc-watch.mjs <秒数> [端口]
import dgram from 'node:dgram'
const seconds = Number(process.argv[2] ?? 30)
const port = Number(process.argv[3] ?? 9001)
const sock = dgram.createSocket('udp4')
const seen = new Map()
let packets = 0
let avatar = null
const readStr = (buf, at) => {
  let end = at
  while (end < buf.length && buf[end] !== 0) end++
  const s = buf.toString('utf8', at, end)
  return [s, (end + 4) & ~3]
}
const handle = (buf) => {
  if (buf.toString('ascii', 0, 7) === '#bundle') {
    let at = 16
    while (at + 4 <= buf.length) {
      const size = buf.readInt32BE(at)
      handle(buf.subarray(at + 4, at + 4 + size))
      at += 4 + size
    }
    return
  }
  packets += 1
  const [addr, a1] = readStr(buf, 0)
  const [tags, a2] = readStr(buf, a1)
  let at = a2
  let value = null
  const t = tags[1]
  if (t === 'f') value = buf.readFloatBE(at)
  else if (t === 'i') value = buf.readInt32BE(at)
  else if (t === 'T') value = true
  else if (t === 'F') value = false
  else if (t === 's') value = readStr(buf, at)[0]
  if (addr === '/avatar/change') { avatar = value; console.log('avatar change', value) }
  if (!addr.includes('/FBT/')) return
  const r = seen.get(addr) ?? { n: 0, min: Infinity, max: -Infinity, last: null }
  r.n += 1
  if (typeof value === 'number') { r.min = Math.min(r.min, value); r.max = Math.max(r.max, value) }
  r.last = value
  seen.set(addr, r)
}
sock.on('message', handle)
sock.on('error', (e) => { console.log('socket error', e.message); process.exit(1) })
sock.bind(port, '127.0.0.1', () => console.log('listening on', port))
setTimeout(() => {
  console.log(JSON.stringify({ packets, avatar, fbtParams: seen.size }))
  for (const [k, r] of [...seen.entries()].sort()) console.log(k.replace('/avatar/parameters/', ''), 'n', r.n, 'range', Number.isFinite(r.min) ? `${r.min.toFixed(2)}..${r.max.toFixed(2)}` : '-', 'last', r.last)
  process.exit(0)
}, seconds * 1000)
