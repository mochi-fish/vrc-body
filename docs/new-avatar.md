# 换一个 avatar

一个 Unity 项目只放一个带骨架的 avatar。项目要关着才能跑无窗口的 Unity。下面 `P` 是项目目录，`SCENE` 是场景路径（如 `Assets/MyAvatar/Scene.unity`），`AV` 是场景里 avatar 的名字（第一次跑完会多一个 `_motion_test` 后缀）。命令都在 Windows 的 Git Bash 里、本仓根目录下跑。

用的 avatar 要是你有权改、有权上传的。量出来的表、导出的肌肉范围都是从这个 avatar 来的，不要放进公开仓库。

1. 复制项目（`Library` 不用带）。从 ProjectGabriel-Remastered（`wsl/common.sh` 里钉的那个提交）拿 `unity_assets/Editor/GabrielFBTRigBuilder.cs` 放进 `P/Assets/Editor/VrcMotion/`。VRChat SDK 要够新才能上传。
2. 把 `unity/Editor/VrcMotionBatch.cs` 也放进 `P/Assets/Editor/VrcMotion/`。
3. 给骨架生成器打补丁（可重复运行）：
   `node tools/patch_rig_builder.cjs P/Assets/Editor/VrcMotion/GabrielFBTRigBuilder.cs`
   它加三件事：胯高带上模型的整体缩放；`FBT_RANGES_PATH` 时无窗口导出肌肉范围；大腿扭转参数 `LLegTW`、`RLegTW`（多占 16 位同步参数，加了要重新上传 avatar）。
4. 建骨架、导出肌肉范围：
   `VRCMOTION_SCENE=$SCENE FBT_RANGES_PATH=<本仓>/calib/muscle_ranges.json "<Unity.exe>" -batchmode -quit -projectPath P -executeMethod VrcMotionBatch.Run -logFile <日志>`
5. 量表（约 1 分钟），两个动作模型各放一份：
   `sh tools/calibrate.sh P SCENE AV calib/kimodo/arm_calib.json`
   `cp calib/kimodo/arm_calib.json calib/ardy/arm_calib.json`
6. 在 WSL 里准备离线重算（要先有录好的测试动作，见 README 的「离线比对」）：`bash wsl/prepare-replay.sh <帧目录前缀>`
7. 算站立时脚的偏差，写回表：
   `sh tools/finish_calib.sh calib/ardy/arm_calib.json P SCENE AV m1`
   Kimodo 那张用 Kimodo 录的动作集（`wsl/kimodo-record.sh m1 k1` 录的就给 `k1`）。
8. 重启动作服务器（`wsl/server-stop.sh`，再 `wsl/server-kimodo.sh` 或 `wsl/server-ardy.sh`），上传 avatar。

对比用 `tools/ab-round.sh`，看数用 `tools/summary.mjs`。跑对比要设 `VRCMOTION_PROJECT`、`VRCMOTION_SCENE_PATH`、`VRCMOTION_AVATAR_NAME`。
