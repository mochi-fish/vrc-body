// SPDX-License-Identifier: AGPL-3.0-only
// 从 motion server 录一批帧存成 jsonl（每行就是服务器发来的原文），给 Unity 离线渲染和对比用。
// 服务器要带 --raw。用法：node record-frames.mjs <ws 地址> <输出目录> [每段秒数]
import { mkdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const url = process.argv[2]
const out = process.argv[3]
const seconds = Number(process.argv[4] ?? 9)
mkdirSync(out, { recursive: true })

const PROMPTS = [
  ['01-wave', 'a person waves hello with the right hand'],
  ['02-walk-turn', 'a person walks forward and then turns around'],
  ['03-sit', 'a person sits down on the ground'],
  ['04-jump', 'a person jumps happily'],
  ['05-clap', 'a person claps their hands'],
  ['06-dance', 'a person dances happily'],
  ['07-bow', 'a person bows'],
  ['08-point', 'a person points at something in front of them with the right hand'],
]

const ws = new WebSocket(url)
let rec = null
let hello = null
let resolveHello
const gotHello = new Promise((r) => { resolveHello = r })
const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const send = (o) => ws.send(JSON.stringify(o))

ws.onerror = (e) => { console.log('error', e.message ?? e.type); process.exit(1) }
ws.onmessage = (ev) => {
  const text = typeof ev.data === 'string' ? ev.data : Buffer.from(ev.data).toString()
  if (hello === null) {
    const m = JSON.parse(text)
    if (m.type === 'hello') { hello = m; resolveHello(); return }
  }
  if (rec !== null && text.includes('"type": "frame"')) rec.push(text)
}

await gotHello
console.log('hello', JSON.stringify(hello))
for (const [name, prompt] of PROMPTS) {
  send({ type: 'reset' })
  await wait(500)
  send({ type: 'prompt', text: 'a person stands still' })
  await wait(4000)
  rec = []
  send({ type: 'prompt', text: prompt })
  await wait(seconds * 1000)
  const lines = rec
  rec = null
  writeFileSync(join(out, `${name}.jsonl`), lines.join('\n') + '\n')
  const hasRaw = lines.length > 0 && lines[0].includes('"smplx"')
  console.log(name, 'frames', lines.length, 'raw', hasRaw, 'bytes', lines.join('').length)
}
send({ type: 'reset' })
await wait(300)
ws.close()
await wait(300)
process.exit(0)
