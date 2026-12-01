# 标定表的格式

`server/arm_calib.py` 用一张表把「原始动作里骨头朝哪」反解成「这个 avatar 的 FBT 参数该是多少」。表是 `tools/calibrate.sh` 在 Unity 里量出来的：走真的 FBT 控制器和约束，把参数一格一格摆一遍，记下骨头实际朝哪（`unity/Runtime/MotionPreview.cs` 的 `CalibrateArms`）。换 avatar 就重量一张。

**表是从具体的 avatar 量出来的**（骨长、头的大小形状、关节转多少），归 avatar 的主人管，本仓不带。`.gitignore` 挡了 `calib/ardy/arm_calib*.json`、`calib/kimodo/arm_calib*.json`、`calib/muscle_ranges*.json`。`calib/example/` 里是公式算出来的合成表（`tools/make_synth_calib.py`），只用来看格式、跑 `tools/test_calib_example.py`，拿它驱动真的 avatar 不会好看。

## 放在哪

```
calib/ardy/rest_pose.json      ARDY 原始动作站立时的朝向（本仓带）
calib/ardy/arm_calib.json      你的 avatar 的表，配 ARDY（自己量）
calib/kimodo/rest_pose.json    Kimodo 原始动作站立时的朝向（本仓带）
calib/kimodo/arm_calib.json    你的 avatar 的表，配 Kimodo（自己量）
calib/muscle_ranges.json       你的 avatar 的肌肉范围（unity/Editor/VrcMotionBatch.cs 导出）
```

`arm_calib.py` 从表所在的目录读 `rest_pose.json`，所以表要放在对应动作模型的目录里。两个动作模型各一张表，是因为 `floorBias`（站着时脚的偏差）要按各自的动作渲染出来算；表的其余部分一样。`wsl/server-*.sh` 每次启动都把表和 `rest_pose.json` 拷进 motion_server，环境变量 `VRC_BODY_CALIB` 可以指到别处。

## rest_pose.json

原始动作（不是 avatar）站立时的样子，由 `tools/measure_chest.py` 从几段站立动作量出来（`wsl/measure-rest.sh`）。它是动作模型的性质，不随 avatar 变。

| 键 | 形状 | 意思 |
|---|---|---|
| `chest`，`hips` | 3×3 | 站立时胸口、胯部相对 T-pose 的旋转（去掉整体朝向） |
| `foot` | `{L, R}` | 站立时脚和小腿的夹角（弧度） |
| `lowest` | 数 | 站立时最低的关节离地多高（米），地面解用 |

## arm_calib.json

方向都是 Unity 坐标（y 向上，avatar 朝 +z），和原始动作比的时候 x 取反。所有格点表的参数轴都是同一套 `grid`（量出来的表是 -1 到 1 的 41 个数）。

必须有的：

| 键 | 形状 | 意思 |
|---|---|---|
| `grid` | N | 参数取值 |
| `L`，`R` | 对象 | 左右手臂，见下 |
| `L.u` | N×N×3 | `ArmUp`=grid[i]、`ArmFB`=grid[j] 时上臂的方向 |
| `L.f0` | N×N×3 | 同上，手肘在 `bentElbow`、不扭时前臂的方向（定弯曲平面） |
| `L.bend` | N | 手臂摆在中间、`Elbow`=grid[i] 时手肘弯多少（弧度） |
| `L.twistGain` | 数 | `ArmTW` 每一个单位前臂绕上臂转多少（弧度）。绝对值小于 0.1 时不解扭转 |

可选的（没有就退回上游的算法，或者那一项不做）：

| 键 | 意思 | 没有时 |
|---|---|---|
| `avatar` | 量的时候场景里 avatar 的名字，`finish_calib.sh` 核对用 | |
| `bentElbow` | 量 `f0` 时手肘参数的值 | |
| `L.s` | N×N×3，肩膀相对胸口的位置 | 不躲头、不按位置贴身体 |
| `h0`，`c0` | 所有参数都是 0 时胯、胸相对 T-pose 的旋转（6 个数：旋转矩阵的前两列） | 用 `rest_pose.json` 的 `hips`、`chest` |
| `legs.L` | `u`（大腿方向 N×N×3，`LegFB`×`LegIO`），`s0`（膝盖不弯时小腿方向），`bend`（膝盖），`twistGain`（大腿扭转，avatar 有 `LLegTW` 才有） | 腿用上游的算法 |
| `legs.Lfoot` | `rest`（T-pose 时脚和小腿的夹角），`dir`（T-pose 时脚骨朝向），`angle`（`FootUD`=grid[i] 时的夹角） | 脚踝用上游的算法 |
| `wrist` | `grid`（W 个），`L`/`R`：W×W 个「手在前臂坐标里的方向」，`WristUD`×`WristIO` | 手腕用上游的算法 |
| `spine`，`head` | `grid`（M 个），`table`：M×M×M×6，三个参数对应的相对旋转 | 躯干、头用上游的算法 |
| `hipsY` | N，`HipsY`=grid[i] 时胯骨的世界高度 | 不解地面 |
| `hipSampleNames`，`hipSamples` | 随机姿势下各参数的值和胯骨高度，拟合「胯骨高度随姿势怎么变」 | 胯高只查 `hipsY` |
| `geom` | `lowest`，`L`/`R`（`hipOffset`、`thigh`、`shin`、`foot` 长度），`arm.L`/`arm.R`（`upper`、`fore`、`hand`），`head`（`pivot`、`center`、`radii`、`spheres`），`body.hips` | 不解地面、不躲头 |
| `floorBias` | 站着时实测脚比该在的位置高多少（米），`finish_calib.sh` 写 | 0 |

开关都在环境变量里（`RETARGET_ARM_CALIB=0` 整张表不用，其余见 `server/arm_calib.py` 开头）。表坏了服务器启动时就报；运行中出错退回上游的结果，只报一次。
