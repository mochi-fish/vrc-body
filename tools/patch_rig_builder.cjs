// SPDX-License-Identifier: AGPL-3.0-only
// 给任何一个项目里的 GabrielFBTRigBuilder.cs 打补丁，可重复运行。换模型、换项目时跑一次，再重建骨架。
// 1. rootPerSmplM 带上 lossyScale：模型整体缩放过时胯高不对
// 2. FBT_RANGES_PATH：无窗口导出肌肉范围不弹对话框
// 3. 大腿扭转参数 LLegTW、RLegTW，多占 16 位同步（233 到 249，上限 256）。加了要重新上传 avatar
// 用法：node patch_rig_builder.cjs <GabrielFBTRigBuilder.cs>
const fs = require('fs')
const f = process.argv[2]
let s = fs.readFileSync(f, 'utf8')
const crlf = s.includes('\r\n')
if (crlf) s = s.replace(/\r\n/g, '\n')

function once(done, a, b) {
  if (s.includes(done)) return false
  const n = s.split(a).length - 1
  if (n !== 1) throw new Error(`anchor x${n}: ${a.slice(0, 80)}`)
  s = s.replace(a, () => b)
  return true
}

const changed = [
  once('lossyScale.y', 'float rootPerSmplM = (hipsStandY / SMPL_STAND_HIPS_M) / animator.humanScale;',
    'float rootPerSmplM = (hipsStandY / SMPL_STAND_HIPS_M) / (animator.humanScale * avatar.transform.lossyScale.y);'),
  once('FBT_RANGES_PATH', 'string path = EditorUtility.SaveFilePanel("Export muscle ranges", "", "muscle_ranges.json", "json");',
    'string path = Environment.GetEnvironmentVariable("FBT_RANGES_PATH") ?? EditorUtility.SaveFilePanel("Export muscle ranges", "", "muscle_ranges.json", "json");'),
  once('"LLegTW"', '            ("LKnee", new[] { ("Left Lower Leg Stretch", 1f) }),\n',
    '            ("LLegTW", new[] { ("Left Upper Leg Twist In-Out", 1f) }),\n            ("LKnee", new[] { ("Left Lower Leg Stretch", 1f) }),\n'),
  once('"RLegTW"', '            ("RKnee", new[] { ("Right Lower Leg Stretch", 1f) }),\n',
    '            ("RLegTW", new[] { ("Right Upper Leg Twist In-Out", 1f) }),\n            ("RKnee", new[] { ("Right Lower Leg Stretch", 1f) }),\n'),
]
if (changed.some(Boolean)) fs.writeFileSync(f, crlf ? s.replace(/\n/g, '\r\n') : s)
console.log(changed.some(Boolean) ? 'patched' : 'already patched')
