// SPDX-License-Identifier: AGPL-3.0-only
#if UNITY_EDITOR
// 在 Unity 里看动作：同一个 avatar、同一个 FBT 控制器，不进 VRChat。不针对具体模型，任何人形 avatar 装了骨架都能用。
// 两种用法：
//   实时（Tools/VrcMotion/Live Preview）：连 motion server（环境变量 VRCMOTION_SERVER，缺省 ws://127.0.0.1:8765），输提示，旁边画原始骨架。
//   离线（VrcMotionPreviewBatch.Render）：读录好的 jsonl，逐帧渲染成图，算 avatar 骨骼方向和原始动作差多少度。
// 判断标准都按骨骼方向算，不看身高比例，所以换模型照样能比。
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.WebSockets;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using UnityEditor;
using UnityEngine;

public class MotionPreview : MonoBehaviour
{
    private static string Controller => string.IsNullOrEmpty(Env("VRCMOTION_CONTROLLER")) ? "Assets/HoppouAI/DesktopFBT/FBT_Action.controller" : Env("VRCMOTION_CONTROLLER");
    private const string ParamPrefix = "FBT/";
    public const string LiveKey = "VrcMotionPreview.Live";
    private float sizeScale = 1f;
    private float SkeletonOffsetX => -1.2f * Mathf.Max(1f, sizeScale);

    // Core-27 的关节顺序（motion_server/retarget_core.py）
    private const int Hips = 0, Spine3 = 4, Neck = 5, Head = 6;
    private const int RArm = 8, RFore = 9, RHand = 10, RHandEnd = 11, RThumb = 12;
    private const int LArm = 14, LFore = 15, LHand = 16, LHandEnd = 17, LThumb = 18;
    private const int RUp = 19, RLeg = 20, RFoot = 21, RToe = 22;
    private const int LUp = 23, LLeg = 24, LFoot = 25, LToe = 26;

    private static readonly int[][] Chains =
    {
        new[] { 0, 1, 2, 3, 4, 5, 6 },
        new[] { 4, 7, 8, 9, 10, 11 }, new[] { 10, 12 },
        new[] { 4, 13, 14, 15, 16, 17 }, new[] { 16, 18 },
        new[] { 0, 19, 20, 21, 22 },
        new[] { 0, 23, 24, 25, 26 },
    };
    private static readonly Color[] ChainColors =
    {
        new Color(.1f, .1f, .1f), new Color(.85f, .3f, .1f), new Color(.85f, .3f, .1f),
        new Color(.1f, .35f, .85f), new Color(.1f, .35f, .85f), new Color(.85f, .3f, .1f), new Color(.1f, .35f, .85f),
    };

    private sealed class BonePair
    {
        public string Name; public HumanBodyBones A, B; public int RawA, RawB;
        public readonly List<float> Errors = new List<float>();
    }

    private static List<BonePair> NewPairs() => new List<BonePair>
    {
        new BonePair { Name = "R.upperarm", A = HumanBodyBones.RightUpperArm, B = HumanBodyBones.RightLowerArm, RawA = RArm, RawB = RFore },
        new BonePair { Name = "R.forearm", A = HumanBodyBones.RightLowerArm, B = HumanBodyBones.RightHand, RawA = RFore, RawB = RHand },
        new BonePair { Name = "L.upperarm", A = HumanBodyBones.LeftUpperArm, B = HumanBodyBones.LeftLowerArm, RawA = LArm, RawB = LFore },
        new BonePair { Name = "L.forearm", A = HumanBodyBones.LeftLowerArm, B = HumanBodyBones.LeftHand, RawA = LFore, RawB = LHand },
        new BonePair { Name = "R.thigh", A = HumanBodyBones.RightUpperLeg, B = HumanBodyBones.RightLowerLeg, RawA = RUp, RawB = RLeg },
        new BonePair { Name = "R.shin", A = HumanBodyBones.RightLowerLeg, B = HumanBodyBones.RightFoot, RawA = RLeg, RawB = RFoot },
        new BonePair { Name = "L.thigh", A = HumanBodyBones.LeftUpperLeg, B = HumanBodyBones.LeftLowerLeg, RawA = LUp, RawB = LLeg },
        new BonePair { Name = "L.shin", A = HumanBodyBones.LeftLowerLeg, B = HumanBodyBones.LeftFoot, RawA = LLeg, RawB = LFoot },
        new BonePair { Name = "torso", A = HumanBodyBones.Hips, B = HumanBodyBones.Head, RawA = Hips, RawB = Head },
        new BonePair { Name = "neck", A = HumanBodyBones.Neck, B = HumanBodyBones.Head, RawA = Neck, RawB = Head },
        new BonePair { Name = "R.hand", A = HumanBodyBones.RightHand, B = HumanBodyBones.RightMiddleProximal, RawA = RHand, RawB = RHandEnd },
        new BonePair { Name = "L.hand", A = HumanBodyBones.LeftHand, B = HumanBodyBones.LeftMiddleProximal, RawA = LHand, RawB = LHandEnd },
        new BonePair { Name = "R.foot", A = HumanBodyBones.RightFoot, B = HumanBodyBones.RightToes, RawA = RFoot, RawB = RToe },
        new BonePair { Name = "L.foot", A = HumanBodyBones.LeftFoot, B = HumanBodyBones.LeftToes, RawA = LFoot, RawB = LToe },
    };

    // 整根骨头的朝向差（带扭转），不只看方向。比的是相对 T-pose 转了多少，模型和原动作的骨头长度、偏移都不影响
    private sealed class OriPair
    {
        public string Name; public HumanBodyBones Bone; public int Raw;
        public readonly List<float> Errors = new List<float>();
    }

    private List<OriPair> NewOris() => new List<OriPair>
    {
        new OriPair { Name = "o.hips", Bone = HumanBodyBones.Hips, Raw = Hips },
        new OriPair { Name = "o.chest", Bone = chestBone, Raw = Spine3 },
        new OriPair { Name = "o.head", Bone = HumanBodyBones.Head, Raw = Head },
        new OriPair { Name = "o.R.thigh", Bone = HumanBodyBones.RightUpperLeg, Raw = RUp },
        new OriPair { Name = "o.R.shin", Bone = HumanBodyBones.RightLowerLeg, Raw = RLeg },
        new OriPair { Name = "o.R.foot", Bone = HumanBodyBones.RightFoot, Raw = RFoot },
        new OriPair { Name = "o.L.thigh", Bone = HumanBodyBones.LeftUpperLeg, Raw = LUp },
        new OriPair { Name = "o.L.shin", Bone = HumanBodyBones.LeftLowerLeg, Raw = LLeg },
        new OriPair { Name = "o.L.foot", Bone = HumanBodyBones.LeftFoot, Raw = LFoot },
    };

    private readonly List<float> wristBendErrors = new List<float>();
    private readonly List<float> headDepths = new List<float>();
    private readonly List<float> handGapErrors = new List<float>();
    private readonly List<Vector3> footErrors = new List<Vector3>();
    private readonly List<float> handGaps = new List<float>();
    private readonly List<float> rawGaps = new List<float>();

    private static Quaternion RawRot(float[] r, int j)
    {
        var o = j * 9;
        // 原动作 x 轴相反：M = F R F，取第 1、2 列
        return Quaternion.LookRotation(new Vector3(-r[o + 2], r[o + 5], r[o + 8]), new Vector3(-r[o + 1], r[o + 4], r[o + 7]));
    }

    /// <summary>手或手臂进了头多深，0 是没进。比例按头的半径算：0.1 是进去一成。</summary>
    private float HeadDepth()
    {
        if (headRadii == Vector3.zero) return 0f;
        var delta = Delta(HumanBodyBones.Head);
        var headNow = animator.GetBoneTransform(HumanBodyBones.Head).position;
        var center = headNow + delta * headCenterRel;
        var inv = Quaternion.Inverse(delta);
        float Depth(Vector3 p)
        {
            if (headSpheres.Count > 0)
                return headSpheres.Max(s => Mathf.Max(0f, 1f - (p - (headNow + delta * (Vector3)s)).magnitude / s.w));
            var q = inv * (p - center);
            q = new Vector3(q.x / headRadii.x, q.y / headRadii.y, q.z / headRadii.z);
            return Mathf.Max(0f, 1f - q.magnitude);
        }
        var worst = 0f;
        foreach (var chain in new[]
        {
            new[] { HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand, HumanBodyBones.LeftMiddleProximal },
            new[] { HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand, HumanBodyBones.RightMiddleProximal },
        })
        {
            for (int i = 0; i + 1 < chain.Length; i++)
            {
                var a = animator.GetBoneTransform(chain[i]);
                var b = animator.GetBoneTransform(chain[i + 1]);
                if (a == null || b == null) continue;
                for (int k = 0; k <= 4; k++) worst = Mathf.Max(worst, Depth(Vector3.Lerp(a.position, b.position, k / 4f)));
            }
        }
        return worst;
    }

    private sealed class Frame
    {
        public Dictionary<string, float> Params; public Vector3[] Joints; public float[] Rots;
    }

    private Animator animator;
    private List<string> fbtNames;
    private readonly Dictionary<string, float> current = new Dictionary<string, float>();
    private Dictionary<string, float> target = new Dictionary<string, float>();
    private LineRenderer[] lines;
    private float tau = 0.07f;
    private bool live;

    // 实时模式
    private ClientWebSocket socket;
    private CancellationTokenSource cancel;
    private readonly object inboxLock = new object();
    private Frame inbox;
    private string status = "not connected";
    private string serverUrl = string.IsNullOrEmpty(Env("VRCMOTION_SERVER")) ? "ws://127.0.0.1:8765" : Env("VRCMOTION_SERVER");
    private string promptText = "a person waves hello with the right hand";
    private int liveFrames;
    private float liveStart = -1f;
    private readonly List<float> floorHeights = new List<float>();
    private readonly Dictionary<string, float> bindFootAngle = new Dictionary<string, float>();
    private readonly Dictionary<string, Vector3> bindFootDir = new Dictionary<string, Vector3>();
    private readonly Dictionary<HumanBodyBones, Quaternion> bindRot = new Dictionary<HumanBodyBones, Quaternion>();
    private readonly Dictionary<HumanBodyBones, Vector3> bindPos = new Dictionary<HumanBodyBones, Vector3>();
    private bool hasToes;
    private Vector3 headCenterRel, headRadii;
    // 头用几个球拼：一个椭球按外框量，下巴、后脑这些角落会漏掉
    private readonly List<Vector4> headSpheres = new List<Vector4>();
    private HumanBodyBones chestBone;
    private readonly List<string> seriesRows = new List<string>();

    private static string Env(string k) => Environment.GetEnvironmentVariable(k);

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    private static void Boot()
    {
        var frames = Env("VRCMOTION_FRAMES");
        var isLive = SessionState.GetBool(LiveKey, false) || !string.IsNullOrEmpty(Env("VRCMOTION_LIVE_SECONDS"));
        calibratePath = Env("VRCMOTION_CALIBRATE");
        if (string.IsNullOrEmpty(frames) && !isLive && string.IsNullOrEmpty(calibratePath)) return;
        var offline = !string.IsNullOrEmpty(frames) || !string.IsNullOrEmpty(calibratePath);
        // 协程里抛异常只进日志，进程不会退。无窗口时等于挂死，这里接住
        if (offline) Application.logMessageReceived += (msg, stack, type) =>
        {
            if (type != LogType.Exception || !(stack ?? "").Contains("MotionPreview")) return;
            Debug.LogError("[VRCMOTION] FAIL exception: " + msg);
            EditorApplication.Exit(1);
        };
        new GameObject("MotionPreview").AddComponent<MotionPreview>().live = !offline;
    }

    private static string calibratePath;

    private static Animator FindAvatar()
    {
        var wanted = Env("VRCMOTION_AVATAR");
        var humans = FindObjectsOfType<Animator>().Where(a => a.isHuman && a.gameObject.activeInHierarchy).ToArray();
        Animator pick;
        if (!string.IsNullOrEmpty(wanted))
        {
            var named = humans.Where(a => a.name == wanted).ToArray();
            if (named.Length > 1) Debug.LogError($"[VRCMOTION] FAIL {named.Length} avatars named '{wanted}'");
            pick = named.Length == 1 ? named[0] : null;
        }
        else
        {
            var selected = Selection.activeGameObject != null ? Selection.activeGameObject.GetComponent<Animator>() : null;
            if (selected != null && selected.isHuman) pick = selected;
            else
            {
                var described = humans.Where(a => a.GetComponents<Component>().Any(c => c != null && c.GetType().Name == "VRCAvatarDescriptor")).ToArray();
                if (described.Length > 1) Debug.LogError("[VRCMOTION] FAIL several avatars, set VRCMOTION_AVATAR or select one: " + string.Join(", ", described.Select(a => a.name)));
                pick = described.Length == 1 ? described[0] : null;
            }
        }
        // 别的模型留在画面里没有意义，也会挡相机
        if (pick != null) foreach (var a in humans) if (a != pick) a.gameObject.SetActive(false);
        return pick;
    }

    private void Start()
    {
        try { StartInner(); }
        catch (Exception e) { Fail("start: " + e.Message + " " + e.StackTrace); }
    }

    private void StartInner()
    {
        animator = FindAvatar();
        if (animator == null) { Fail("no humanoid avatar found"); return; }
        // 所有量的东西都在原点、朝 +Z 时量。场景里还是 T-pose，脚是平的
        animator.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
        foreach (HumanBodyBones b in Enum.GetValues(typeof(HumanBodyBones)))
        {
            if (b == HumanBodyBones.LastBone) continue;
            var t = animator.GetBoneTransform(b);
            if (t == null) continue;
            bindRot[b] = t.rotation;
            bindPos[b] = t.position;
        }
        chestBone = bindRot.ContainsKey(HumanBodyBones.UpperChest) ? HumanBodyBones.UpperChest : bindRot.ContainsKey(HumanBodyBones.Chest) ? HumanBodyBones.Chest : HumanBodyBones.Spine;
        hasToes = bindRot.ContainsKey(HumanBodyBones.LeftToes) && bindRot.ContainsKey(HumanBodyBones.RightToes);
        if (hasToes)
        {
            // 量这时候脚和小腿的夹角，当「脚放平」的基准。还有脚骨 T-pose 时的朝向，转到原动作的脚的旋转上就是要的方向
            bindFootAngle["L"] = Vector3.Angle(BoneDir(HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot), BoneDir(HumanBodyBones.LeftFoot, HumanBodyBones.LeftToes)) * Mathf.Deg2Rad;
            bindFootAngle["R"] = Vector3.Angle(BoneDir(HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot), BoneDir(HumanBodyBones.RightFoot, HumanBodyBones.RightToes)) * Mathf.Deg2Rad;
            bindFootDir["L"] = BoneDir(HumanBodyBones.LeftFoot, HumanBodyBones.LeftToes);
            bindFootDir["R"] = BoneDir(HumanBodyBones.RightFoot, HumanBodyBones.RightToes);
        }
        else Debug.Log("[VRCMOTION] no toe bones: feet stay at their default");
        bindGeom = GeomJson();
        sizeScale = Mathf.Clamp((bindPos[HumanBodyBones.Head].y + headCenterRel.y + headRadii.y) / 1.7f, .4f, 3f);
        if (animator.transform.Find("FBT_HipsPitchProxy") == null) { Fail("no rig on this avatar: run VrcMotionBatch.Run first"); return; }
        var ctrl = AssetDatabase.LoadAssetAtPath<RuntimeAnimatorController>(Controller);
        if (ctrl == null) { Fail("rig controller missing: build the rig first"); return; }
        animator.runtimeAnimatorController = ctrl;
        animator.applyRootMotion = false;
        animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
        fbtNames = animator.parameters
            .Where(p => p.type == AnimatorControllerParameterType.Float && p.name.StartsWith(ParamPrefix) && p.name != "FBT/One")
            .Select(p => p.name.Substring(ParamPrefix.Length)).ToList();
        foreach (var n in fbtNames) current[n] = 0f;
        animator.SetBool("IsLocal", true);
        animator.SetBool("FBT/Enable", true);
        Debug.Log($"[VRCMOTION] preview on '{animator.name}', params {fbtNames.Count}, live {live}");

        BuildStage();
        if (live) { LiveCamera(); StartCoroutine(Connect()); }
        else if (!string.IsNullOrEmpty(calibratePath)) StartCoroutine(CalibrateArms());
        else StartCoroutine(RenderAll());
    }

    private string bindGeom = "{}";

    private float BoneDist(HumanBodyBones a, HumanBodyBones b) =>
        Vector3.Distance(animator.GetBoneTransform(a).position, animator.GetBoneTransform(b).position);

    /// <summary>T-pose 时的腿长（世界米），带上 scale。换模型自动跟着变。</summary>
    private string GeomJson()
    {
        string F(float v) => v.ToString("F4", CultureInfo.InvariantCulture);
        string Side(HumanBodyBones up, HumanBodyBones low, HumanBodyBones foot, HumanBodyBones toe) =>
            "{\"hipOffset\":" + F(BoneDist(HumanBodyBones.Hips, up)) + ",\"thigh\":" + F(BoneDist(up, low)) + ",\"shin\":" + F(BoneDist(low, foot)) + ",\"foot\":" + (hasToes ? F(BoneDist(foot, toe)) : "0") + "}";
        string Arm(HumanBodyBones up, HumanBodyBones low, HumanBodyBones hand, HumanBodyBones mid, HumanBodyBones tip)
        {
            var handLen = bindPos.ContainsKey(tip) ? BoneDist(hand, tip) * 1.15f : bindPos.ContainsKey(mid) ? BoneDist(hand, mid) * 2f : BoneDist(low, hand) * .7f;
            return "{\"upper\":" + F(BoneDist(up, low)) + ",\"fore\":" + F(BoneDist(low, hand)) + ",\"hand\":" + F(handLen) + "}";
        }
        var lowest = new[] { HumanBodyBones.LeftFoot, HumanBodyBones.RightFoot, HumanBodyBones.LeftToes, HumanBodyBones.RightToes }.Where(b => bindPos.ContainsKey(b)).Min(b => bindPos[b].y);
        var head = MeasureHead();
        return string.Format(CultureInfo.InvariantCulture, "{{\"lowest\":{0:F4},\"L\":{1},\"R\":{2},\"arm\":{{\"L\":{3},\"R\":{4}}},\"head\":{5},\"body\":{{\"hips\":{6}}}}}", lowest,
            Side(HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot, HumanBodyBones.LeftToes),
            Side(HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot, HumanBodyBones.RightToes),
            Arm(HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand, HumanBodyBones.LeftMiddleProximal, HumanBodyBones.LeftMiddleDistal),
            Arm(HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand, HumanBodyBones.RightMiddleProximal, HumanBodyBones.RightMiddleDistal),
            head, V(bindPos[HumanBodyBones.Hips] - bindPos[chestBone]));
    }

    /// <summary>头有多大：蒙皮到头骨上的顶点的范围（去掉两头各 1%，头发尖不算）。网格读不了就按脖子长估一个。</summary>
    private string MeasureHead()
    {
        var head = animator.GetBoneTransform(HumanBodyBones.Head);
        var pts = new List<Vector3>();
        foreach (var smr in animator.GetComponentsInChildren<SkinnedMeshRenderer>(true))
        {
            var mesh = smr.sharedMesh;
            if (mesh == null || !mesh.isReadable) continue;
            var idx = Array.IndexOf(smr.bones, head);
            if (idx < 0) continue;
            var weights = mesh.boneWeights;
            if (weights.Length == 0) continue;
            var verts = mesh.vertices;
            var bone = head.localToWorldMatrix * mesh.bindposes[idx];
            for (int i = 0; i < weights.Length; i++)
            {
                var w = weights[i];
                var total = (w.boneIndex0 == idx ? w.weight0 : 0f) + (w.boneIndex1 == idx ? w.weight1 : 0f) + (w.boneIndex2 == idx ? w.weight2 : 0f) + (w.boneIndex3 == idx ? w.weight3 : 0f);
                if (total >= .5f) pts.Add(bone.MultiplyPoint3x4(verts[i]));
            }
        }
        var headPos = head.position;
        if (pts.Count >= 50)
        {
            float Lo(IEnumerable<float> v) { var a = v.OrderBy(x => x).ToArray(); return a[a.Length / 100]; }
            float Hi(IEnumerable<float> v) { var a = v.OrderBy(x => x).ToArray(); return a[a.Length - 1 - a.Length / 100]; }
            var min = new Vector3(Lo(pts.Select(p => p.x)), Lo(pts.Select(p => p.y)), Lo(pts.Select(p => p.z)));
            var max = new Vector3(Hi(pts.Select(p => p.x)), Hi(pts.Select(p => p.y)), Hi(pts.Select(p => p.z)));
            headCenterRel = (min + max) / 2f - headPos;
            headRadii = (max - min) / 2f;
            FitHeadSpheres(pts.Where(p => p.x >= min.x && p.x <= max.x && p.y >= min.y && p.y <= max.y && p.z >= min.z && p.z <= max.z).ToList(), headPos);
        }
        else
        {
            var neck = bindPos.ContainsKey(HumanBodyBones.Neck) ? Vector3.Distance(bindPos[HumanBodyBones.Neck], headPos) : .08f;
            headCenterRel = Vector3.up * neck;
            headRadii = Vector3.one * neck * 1.3f;
            Debug.Log("[VRCMOTION] head mesh not readable, estimated from the neck");
        }
        var pivot = headPos - bindPos[chestBone];
        Debug.Log($"[VRCMOTION] head: {pts.Count} verts, center rel {headCenterRel:F3}, radii {headRadii:F3}, pivot {pivot:F3}");
        var spheres = string.Join(",", headSpheres.Select(s => string.Format(CultureInfo.InvariantCulture, "[{0:F4},{1:F4},{2:F4},{3:F4}]", s.x, s.y, s.z, s.w)));
        return "{\"pivot\":" + V(pivot) + ",\"center\":" + V(headCenterRel) + ",\"radii\":" + V(headRadii) + ",\"spheres\":[" + spheres + "]}";
    }

    /// <summary>头部顶点分成四团（k-means），每团一个球，半径取团里九成顶点到球心的距离。坐标相对头骨，T-pose 世界朝向。</summary>
    private void FitHeadSpheres(List<Vector3> pts, Vector3 headPos)
    {
        headSpheres.Clear();
        const int K = 4;
        if (pts.Count < K * 20) return;
        var centers = new List<Vector3> { pts.Aggregate(Vector3.zero, (a, p) => a + p) / pts.Count };
        while (centers.Count < K) centers.Add(pts.OrderByDescending(p => centers.Min(c => (p - c).sqrMagnitude)).First());
        var owner = new int[pts.Count];
        for (int it = 0; it < 20; it++)
        {
            for (int i = 0; i < pts.Count; i++)
            {
                var best = 0;
                for (int k = 1; k < K; k++) if ((pts[i] - centers[k]).sqrMagnitude < (pts[i] - centers[best]).sqrMagnitude) best = k;
                owner[i] = best;
            }
            for (int k = 0; k < K; k++)
            {
                var mine = Enumerable.Range(0, pts.Count).Where(i => owner[i] == k).Select(i => pts[i]).ToList();
                if (mine.Count > 0) centers[k] = mine.Aggregate(Vector3.zero, (a, p) => a + p) / mine.Count;
            }
        }
        for (int k = 0; k < K; k++)
        {
            var d = Enumerable.Range(0, pts.Count).Where(i => owner[i] == k).Select(i => (pts[i] - centers[k]).magnitude).OrderBy(x => x).ToArray();
            if (d.Length < 10) continue;
            var c = centers[k] - headPos;
            headSpheres.Add(new Vector4(c.x, c.y, c.z, d[(int)(d.Length * .9f)]));
        }
        Debug.Log("[VRCMOTION] head spheres: " + string.Join(" ", headSpheres.Select(s => $"({s.x:F3},{s.y:F3},{s.z:F3} r{s.w:F3})")));
    }

    /// <summary>骨头相对 T-pose 转了多少（世界坐标）。原动作的 rotmats 也是这个意思。</summary>
    private Quaternion Delta(HumanBodyBones b) => animator.GetBoneTransform(b).rotation * Quaternion.Inverse(bindRot[b]);

    private static string Q6(Quaternion q)
    {
        var x = q * Vector3.right;
        var y = q * Vector3.up;
        return string.Format(CultureInfo.InvariantCulture, "{0:F5},{1:F5},{2:F5},{3:F5},{4:F5},{5:F5}", x.x, x.y, x.z, y.x, y.y, y.z);
    }

    // ---- 量手臂：走真的控制器和约束，把参数摆一遍，记骨骼实际朝向。换模型重量一遍 ----
    private void SetParam(string name, float v) => animator.SetFloat(ParamPrefix + name, v);

    private IEnumerator Settle(int frames)
    {
        for (int i = 0; i < frames; i++) yield return null;
    }

    private Vector3 BoneDir(HumanBodyBones a, HumanBodyBones b) =>
        (animator.GetBoneTransform(b).position - animator.GetBoneTransform(a).position).normalized;

    private static string V(Vector3 v) => string.Format(CultureInfo.InvariantCulture, "[{0:F5},{1:F5},{2:F5}]", v.x, v.y, v.z);

    private static float SignedAround(Vector3 axis, Vector3 from, Vector3 to)
    {
        var a = Vector3.ProjectOnPlane(from, axis);
        var b = Vector3.ProjectOnPlane(to, axis);
        return Mathf.Atan2(Vector3.Dot(axis, Vector3.Cross(a, b)), Vector3.Dot(a, b));
    }

    private IEnumerator CalibrateArms()
    {
        const int N = 41;
        const float BentElbow = -0.3f;
        Time.captureFramerate = 30;
        foreach (var n in fbtNames) SetParam(n, 0f);
        yield return Settle(30);
        // 所有参数都是 0 时胯和胸相对 T-pose 转了多少。手臂和腿的表都是在这个姿势下量的
        var zeroPose = "\"h0\":[" + Q6(Delta(HumanBodyBones.Hips)) + "],\n\"c0\":[" + Q6(Delta(chestBone)) + "],\n";
        var grid = Enumerable.Range(0, N).Select(i => -1f + 2f * i / (N - 1)).ToArray();
        var sides = new[]
        {
            ("L", HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand),
            ("R", HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand),
        };
        var u = new Dictionary<string, Vector3[,]>();
        var f = new Dictionary<string, Vector3[,]>();
        var shoulder = new Dictionary<string, Vector3[,]>();
        foreach (var s in sides) { u[s.Item1] = new Vector3[N, N]; f[s.Item1] = new Vector3[N, N]; shoulder[s.Item1] = new Vector3[N, N]; }

        foreach (var s in sides) { SetParam(s.Item1 + "Elbow", BentElbow); SetParam(s.Item1 + "ArmTW", 0f); }
        for (int i = 0; i < N; i++)
        {
            for (int j = 0; j < N; j++)
            {
                foreach (var s in sides) { SetParam(s.Item1 + "ArmUp", grid[i]); SetParam(s.Item1 + "ArmFB", grid[j]); }
                yield return Settle(j == 0 ? 8 : 3);
                foreach (var s in sides)
                {
                    u[s.Item1][i, j] = BoneDir(s.Item2, s.Item3);
                    f[s.Item1][i, j] = BoneDir(s.Item3, s.Item4);
                    shoulder[s.Item1][i, j] = animator.GetBoneTransform(s.Item2).position - animator.GetBoneTransform(chestBone).position;
                }
            }
            if (i % 10 == 0) Debug.Log($"[VRCMOTION] calibrate row {i}/{N}");
        }

        var json = new StringBuilder("{\n");
        json.Append($"\"avatar\":{Quote(animator.name)},\n\"bentElbow\":{BentElbow.ToString(CultureInfo.InvariantCulture)},\n");
        json.Append(zeroPose);
        json.Append("\"grid\":[" + string.Join(",", grid.Select(g => g.ToString("F4", CultureInfo.InvariantCulture))) + "],\n");

        foreach (var s in sides)
        {
            // 手肘：手臂摆在中间，只动手肘
            SetParam(s.Item1 + "ArmUp", 0f); SetParam(s.Item1 + "ArmFB", 0f); SetParam(s.Item1 + "ArmTW", 0f);
            var bends = new float[N];
            for (int i = 0; i < N; i++)
            {
                SetParam(s.Item1 + "Elbow", grid[i]);
                yield return Settle(i == 0 ? 8 : 3);
                bends[i] = Vector3.Angle(BoneDir(s.Item2, s.Item3), BoneDir(s.Item3, s.Item4)) * Mathf.Deg2Rad;
            }
            // 扭转：转一个单位，前臂绕上臂转多少
            SetParam(s.Item1 + "Elbow", BentElbow);
            SetParam(s.Item1 + "ArmTW", -0.5f);
            yield return Settle(8);
            var fMinus = BoneDir(s.Item3, s.Item4);
            SetParam(s.Item1 + "ArmTW", 0.5f);
            yield return Settle(8);
            var fPlus = BoneDir(s.Item3, s.Item4);
            var axis = BoneDir(s.Item2, s.Item3);
            var gain = SignedAround(axis, fMinus, fPlus);
            SetParam(s.Item1 + "ArmTW", 0f);

            json.Append($"\"{s.Item1}\":{{\"twistGain\":{gain.ToString("F5", CultureInfo.InvariantCulture)},\n");
            json.Append("\"bend\":[" + string.Join(",", bends.Select(b => b.ToString("F5", CultureInfo.InvariantCulture))) + "],\n");
            var us = new List<string>();
            var fs = new List<string>();
            var shs = new List<string>();
            for (int i = 0; i < N; i++)
            {
                us.Add("[" + string.Join(",", Enumerable.Range(0, N).Select(j => V(u[s.Item1][i, j]))) + "]");
                fs.Add("[" + string.Join(",", Enumerable.Range(0, N).Select(j => V(f[s.Item1][i, j]))) + "]");
                shs.Add("[" + string.Join(",", Enumerable.Range(0, N).Select(j => V(shoulder[s.Item1][i, j]))) + "]");
            }
            json.Append("\"u\":[" + string.Join(",", us) + "],\n\"f0\":[" + string.Join(",", fs) + "],\n\"s\":[" + string.Join(",", shs) + "]}");
            json.Append(s.Item1 == "L" ? ",\n" : "\n");
            Debug.Log($"[VRCMOTION] {s.Item1}: twist gain {gain * Mathf.Rad2Deg:F1} deg per unit, bend {bends[0] * Mathf.Rad2Deg:F0}..{bends[N - 1] * Mathf.Rad2Deg:F0} deg");
        }
        // 腿：同样的办法。没有大腿扭转参数，所以只量大腿朝向和膝盖弯曲
        foreach (var s in sides)
        {
            SetParam(s.Item1 + "ArmUp", -0.6f); SetParam(s.Item1 + "ArmFB", 0f); SetParam(s.Item1 + "ArmTW", 0f); SetParam(s.Item1 + "Elbow", 1f);
        }
        var legs = new[]
        {
            ("L", HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot),
            ("R", HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot),
        };
        var thigh = new Dictionary<string, Vector3[,]>();
        var shin0 = new Dictionary<string, Vector3[,]>();
        foreach (var s in legs) { thigh[s.Item1] = new Vector3[N, N]; shin0[s.Item1] = new Vector3[N, N]; SetParam(s.Item1 + "Knee", 0f); }
        for (int i = 0; i < N; i++)
        {
            for (int j = 0; j < N; j++)
            {
                foreach (var s in legs) { SetParam(s.Item1 + "LegFB", grid[i]); SetParam(s.Item1 + "LegIO", grid[j]); }
                yield return Settle(j == 0 ? 8 : 3);
                foreach (var s in legs) { thigh[s.Item1][i, j] = BoneDir(s.Item2, s.Item3); shin0[s.Item1][i, j] = BoneDir(s.Item3, s.Item4); }
            }
        }
        foreach (var s in legs) { SetParam(s.Item1 + "LegFB", 0.58f); SetParam(s.Item1 + "LegIO", 0f); }
        json.Append(",\"legs\":{\n");
        foreach (var s in legs)
        {
            // 脚踝：只动脚，记脚和小腿的夹角
            var toes = s.Item1 == "L" ? HumanBodyBones.LeftToes : HumanBodyBones.RightToes;
            SetParam(s.Item1 + "Knee", 0.85f);
            if (hasToes)
            {
                var footAngles = new float[N];
                for (int i = 0; i < N; i++)
                {
                    SetParam(s.Item1 + "FootUD", grid[i]);
                    yield return Settle(i == 0 ? 8 : 3);
                    footAngles[i] = Vector3.Angle(BoneDir(s.Item3, s.Item4), BoneDir(s.Item4, toes)) * Mathf.Deg2Rad;
                }
                SetParam(s.Item1 + "FootUD", -0.3f);
                json.Append($"\"{s.Item1}foot\":{{\"rest\":{bindFootAngle[s.Item1].ToString("F5", CultureInfo.InvariantCulture)},\"dir\":{V(bindFootDir[s.Item1])},\"angle\":[" + string.Join(",", footAngles.Select(b => b.ToString("F5", CultureInfo.InvariantCulture))) + "]},\n");
                Debug.Log($"[VRCMOTION] {s.Item1} foot: angle {footAngles[0] * Mathf.Rad2Deg:F0}..{footAngles[N - 1] * Mathf.Rad2Deg:F0} deg, flat at {bindFootAngle[s.Item1] * Mathf.Rad2Deg:F0}");
            }
            // 大腿扭转：转一个单位，小腿绕大腿转多少。骨架里有这个参数才量
            var legGain = "";
            if (fbtNames.Contains(s.Item1 + "LegTW"))
            {
                SetParam(s.Item1 + "Knee", 0f);
                SetParam(s.Item1 + "LegTW", -0.5f);
                yield return Settle(8);
                var sMinus = BoneDir(s.Item3, s.Item4);
                SetParam(s.Item1 + "LegTW", 0.5f);
                yield return Settle(8);
                var sPlus = BoneDir(s.Item3, s.Item4);
                var g = SignedAround(BoneDir(s.Item2, s.Item3), sMinus, sPlus);
                SetParam(s.Item1 + "LegTW", 0f);
                legGain = "\"twistGain\":" + g.ToString("F5", CultureInfo.InvariantCulture) + ",";
                Debug.Log($"[VRCMOTION] {s.Item1} leg twist: {g * Mathf.Rad2Deg:F1} deg per unit");
            }
            var bends = new float[N];
            for (int i = 0; i < N; i++)
            {
                SetParam(s.Item1 + "Knee", grid[i]);
                yield return Settle(i == 0 ? 8 : 3);
                bends[i] = Vector3.Angle(BoneDir(s.Item2, s.Item3), BoneDir(s.Item3, s.Item4)) * Mathf.Deg2Rad;
            }
            SetParam(s.Item1 + "Knee", 0.85f);
            json.Append($"\"{s.Item1}\":{{{legGain}\"bend\":[" + string.Join(",", bends.Select(b => b.ToString("F5", CultureInfo.InvariantCulture))) + "],\n");
            var us = new List<string>();
            var ss = new List<string>();
            for (int i = 0; i < N; i++)
            {
                us.Add("[" + string.Join(",", Enumerable.Range(0, N).Select(j => V(thigh[s.Item1][i, j]))) + "]");
                ss.Add("[" + string.Join(",", Enumerable.Range(0, N).Select(j => V(shin0[s.Item1][i, j]))) + "]");
            }
            json.Append("\"u\":[" + string.Join(",", us) + "],\n\"s0\":[" + string.Join(",", ss) + "]}");
            json.Append(s.Item1 == "L" ? ",\n" : "\n");
            Debug.Log($"[VRCMOTION] {s.Item1} leg: knee bend {bends[0] * Mathf.Rad2Deg:F0}..{bends[N - 1] * Mathf.Rad2Deg:F0} deg");
        }
        json.Append("},\n");

        // 手腕：手指向哪，放在前臂自己的坐标里量。前臂的坐标由手肘转轴定：x 是前臂方向，y 是上臂叉乘前臂
        foreach (var s in sides) { SetParam(s.Item1 + "ArmUp", 0f); SetParam(s.Item1 + "ArmFB", 0f); SetParam(s.Item1 + "ArmTW", 0f); SetParam(s.Item1 + "Elbow", BentElbow); }
        const int W = 21;
        var wristGrid = Enumerable.Range(0, W).Select(i => -1f + 2f * i / (W - 1)).ToArray();
        var mid = new Dictionary<string, HumanBodyBones> { ["L"] = HumanBodyBones.LeftMiddleProximal, ["R"] = HumanBodyBones.RightMiddleProximal };
        var wristSides = sides.Where(s => bindRot.ContainsKey(mid[s.Item1])).ToArray();
        if (wristSides.Length > 0)
        {
            var rows = wristSides.ToDictionary(s => s.Item1, s => new List<string>());
            yield return Settle(10);
            for (int i = 0; i < W; i++)
            {
                for (int j = 0; j < W; j++)
                {
                    foreach (var s in wristSides) { SetParam(s.Item1 + "WristUD", wristGrid[i]); SetParam(s.Item1 + "WristIO", wristGrid[j]); }
                    yield return Settle(j == 0 ? 8 : 4);
                    foreach (var s in wristSides)
                    {
                        var fore = BoneDir(s.Item3, s.Item4);
                        var hinge = Vector3.Cross(BoneDir(s.Item2, s.Item3), fore).normalized;
                        var side3 = Vector3.Cross(fore, hinge);
                        var hand = BoneDir(s.Item4, mid[s.Item1]);
                        rows[s.Item1].Add(string.Format(CultureInfo.InvariantCulture, "{0:F5},{1:F5},{2:F5}", Vector3.Dot(hand, fore), Vector3.Dot(hand, hinge), Vector3.Dot(hand, side3)));
                    }
                }
            }
            foreach (var s in wristSides) { SetParam(s.Item1 + "WristUD", 0f); SetParam(s.Item1 + "WristIO", 0f); }
            json.Append("\"wrist\":{\"grid\":[" + string.Join(",", wristGrid.Select(g => g.ToString("F4", CultureInfo.InvariantCulture))) + "]");
            foreach (var s in wristSides) json.Append($",\"{s.Item1}\":[" + string.Join(",", rows[s.Item1]) + "]");
            json.Append("},\n");
        }

        // 躯干和头：三个参数对应一个旋转。Unity 的肌肉是分摊到几节骨头上的，各模型不一样，直接量
        const int M = 11;
        var grid3 = Enumerable.Range(0, M).Select(i => -1f + 2f * i / (M - 1)).ToArray();
        var grid3Json = "[" + string.Join(",", grid3.Select(g => g.ToString("F4", CultureInfo.InvariantCulture))) + "]";
        foreach (var part in new[] { ("spine", "SpineFB", "SpineLR", "SpineTW"), ("head", "HeadNod", "HeadTilt", "HeadTurn") })
        {
            var cells = new List<string>(M * M * M);
            for (int i = 0; i < M; i++)
                for (int j = 0; j < M; j++)
                    for (int k = 0; k < M; k++)
                    {
                        SetParam(part.Item2, grid3[i]); SetParam(part.Item3, grid3[j]); SetParam(part.Item4, grid3[k]);
                        yield return Settle(k == 0 ? 10 : 6);
                        var rel = part.Item1 == "spine"
                            ? Quaternion.Inverse(Delta(HumanBodyBones.Hips)) * Delta(chestBone)
                            : Quaternion.Inverse(Delta(chestBone)) * Delta(HumanBodyBones.Head);
                        cells.Add(Q6(rel));
                    }
            SetParam(part.Item2, 0f); SetParam(part.Item3, 0f); SetParam(part.Item4, 0f);
            json.Append($"\"{part.Item1}\":{{\"grid\":{grid3Json},\"table\":[" + string.Join(",", cells) + "]},\n");
            Debug.Log($"[VRCMOTION] {part.Item1} table done");
        }
        yield return Settle(10);

        // 胯高：参数对应胯部骨头的世界高度。腿长用 T-pose 时量的（Start 里）
        var hipsY = new float[N];
        for (int i = 0; i < N; i++)
        {
            SetParam("HipsY", grid[i]);
            yield return Settle(i == 0 ? 8 : 3);
            hipsY[i] = animator.GetBoneTransform(HumanBodyBones.Hips).position.y;
        }
        SetParam("HipsY", 0f);
        json.Append("\"hipsY\":[" + string.Join(",", hipsY.Select(b => b.ToString("F5", CultureInfo.InvariantCulture))) + "],\n");

        // 胯骨高度还随姿势变：Unity 的 RootT 是身体重心，腿一抬重心上移，胯骨相对下沉。摆几百个随机姿势，给重算的时候拟合用
        var names = new[] { "LLegFB", "LLegIO", "LKnee", "RLegFB", "RLegIO", "RKnee", "SpineFB", "SpineLR", "SpineTW", "LArmUp", "LArmFB", "LElbow", "RArmUp", "RArmFB", "RElbow", "HeadNod", "HeadTilt", "HeadTurn", "LArmTW", "RArmTW", "LLegTW", "RLegTW" }.Where(n => fbtNames.Contains(n)).ToArray();
        var rng = new System.Random(12345);
        var samples = new List<string>();
        // 后 200 个在站立附近：平时大多在站着，这里差几厘米最显眼（脚悬空）
        var stand = new Dictionary<string, float> { ["LLegFB"] = .58f, ["RLegFB"] = .58f, ["LLegIO"] = 0f, ["RLegIO"] = 0f, ["LKnee"] = .85f, ["RKnee"] = .85f, ["SpineFB"] = 0f, ["SpineLR"] = 0f, ["SpineTW"] = 0f, ["LArmUp"] = -.6f, ["RArmUp"] = -.6f, ["LArmFB"] = .1f, ["RArmFB"] = .1f, ["LElbow"] = 1f, ["RElbow"] = 1f, ["HeadNod"] = 0f, ["HeadTilt"] = 0f, ["HeadTurn"] = 0f, ["LArmTW"] = 0f, ["RArmTW"] = 0f, ["LLegTW"] = 0f, ["RLegTW"] = 0f };
        for (int k = 0; k < 700; k++)
        {
            var vals = new float[names.Length];
            for (int n = 0; n < names.Length; n++)
            {
                var r = (float)rng.NextDouble();
                var isKneeOrElbow = names[n].EndsWith("Knee") || names[n].EndsWith("Elbow");
                vals[n] = k >= 500 ? Mathf.Clamp(stand[names[n]] + (r - .5f) * .3f, -1f, 1f) : isKneeOrElbow ? -0.5f + 1.5f * r : -1f + 2f * r;
                SetParam(names[n], vals[n]);
            }
            yield return Settle(4);
            samples.Add("[" + string.Join(",", vals.Select(v => v.ToString("F4", CultureInfo.InvariantCulture))) + "," + animator.GetBoneTransform(HumanBodyBones.Hips).position.y.ToString("F5", CultureInfo.InvariantCulture) + "]");
        }
        json.Append("\"hipSampleNames\":[" + string.Join(",", names.Select(n => "\"" + n + "\"")) + "],\n");
        json.Append("\"hipSamples\":[" + string.Join(",", samples) + "],\n");
        json.Append("\"geom\":" + bindGeom + "}\n");
        Debug.Log($"[VRCMOTION] hips height {hipsY[0]:F2}..{hipsY[N - 1]:F2}, geom {bindGeom}");
        var calibDir = Path.GetDirectoryName(calibratePath);
        if (!string.IsNullOrEmpty(calibDir)) Directory.CreateDirectory(calibDir);
        File.WriteAllText(calibratePath, json.ToString());
        Debug.Log("[VRCMOTION] calibrate done");
        EditorApplication.Exit(0);
    }

    private void Fail(string why)
    {
        Debug.LogError("[VRCMOTION] FAIL " + why);
        status = why;
        if (!live) EditorApplication.Exit(1);
    }

    // ---- 场景：地面和骨架 ----
    private void BuildStage()
    {
        foreach (var cam in FindObjectsOfType<Camera>()) cam.enabled = false;
        var floor = GameObject.CreatePrimitive(PrimitiveType.Plane);
        floor.name = "PreviewFloor";
        floor.transform.position = new Vector3(0, -0.002f, 0);
        floor.transform.localScale = Vector3.one * 2f;
        var sh = Shader.Find("Standard");
        floor.GetComponent<Renderer>().material = new Material(sh) { color = new Color(.78f, .78f, .76f) };
        Destroy(floor.GetComponent<Collider>());

        var lineMat = new Material(Shader.Find("Sprites/Default"));
        lines = new LineRenderer[Chains.Length];
        for (int i = 0; i < Chains.Length; i++)
        {
            var g = new GameObject("RawChain" + i);
            g.transform.SetParent(transform, false);
            var lr = g.AddComponent<LineRenderer>();
            lr.material = lineMat;
            lr.startColor = lr.endColor = ChainColors[i];
            lr.startWidth = lr.endWidth = 0.022f;
            lr.positionCount = Chains[i].Length;
            lr.useWorldSpace = true;
            lines[i] = lr;
        }
    }

    /// <summary>原始关节换到 Unity 坐标，去掉平移和朝向（avatar 在原地、朝 +Z，这样才能比）。</summary>
    private static Vector3[] Normalize(Vector3[] joints)
    {
        var flipped = joints.Select(p => new Vector3(-p.x, p.y, p.z)).ToArray();
        var across = flipped[RUp] - flipped[LUp];
        var rot = Quaternion.Euler(0, Mathf.Atan2(across.z, across.x) * Mathf.Rad2Deg, 0);
        var origin = new Vector3(flipped[Hips].x, 0, flipped[Hips].z);
        return flipped.Select(p => rot * (p - origin)).ToArray();
    }

    private void ShowSkeleton(Vector3[] norm)
    {
        var offset = new Vector3(SkeletonOffsetX, 0, 0);
        for (int i = 0; i < Chains.Length; i++)
            for (int k = 0; k < Chains[i].Length; k++)
                lines[i].SetPosition(k, norm[Chains[i][k]] + offset);
    }

    private void ApplySmoothed(float dt)
    {
        var a = tau <= 0f ? 1f : 1f - Mathf.Exp(-dt / tau);
        foreach (var n in fbtNames)
        {
            target.TryGetValue(n, out var t);
            current[n] += (t - current[n]) * a;
            animator.SetFloat(ParamPrefix + n, current[n]);
        }
    }

    // ---- 帧解析 ----
    private static readonly Regex NumberField = new Regex("\"(_?\\w+)\":\\s*(-?\\d+(?:\\.\\d+)?(?:[eE][-+]?\\d+)?)", RegexOptions.Compiled);

    private static Frame ParseFrame(string text)
    {
        var start = text.IndexOf("\"params\"", StringComparison.Ordinal);
        if (start < 0) return null;
        var open = text.IndexOf('{', start);
        var close = text.IndexOf('}', open);
        var map = new Dictionary<string, float>();
        foreach (Match m in NumberField.Matches(text.Substring(open, close - open)))
            map[m.Groups[1].Value] = float.Parse(m.Groups[2].Value, CultureInfo.InvariantCulture);
        Vector3[] joints = null;
        var jk = text.IndexOf("\"joints\"", close, StringComparison.Ordinal);
        if (jk >= 0)
        {
            var a = text.IndexOf('[', jk);
            var b = text.IndexOf(']', a);
            var nums = text.Substring(a + 1, b - a - 1).Split(',').Select(s => float.Parse(s, CultureInfo.InvariantCulture)).ToArray();
            joints = new Vector3[nums.Length / 3];
            for (int i = 0; i < joints.Length; i++) joints[i] = new Vector3(nums[i * 3], nums[i * 3 + 1], nums[i * 3 + 2]);
        }
        float[] rots = null;
        var rk = text.IndexOf("\"rots\"", close, StringComparison.Ordinal);
        if (rk >= 0)
        {
            var a = text.IndexOf('[', rk);
            var b = text.IndexOf(']', a);
            rots = text.Substring(a + 1, b - a - 1).Split(',').Select(s => float.Parse(s, CultureInfo.InvariantCulture)).ToArray();
        }
        return new Frame { Params = map, Joints = joints, Rots = rots };
    }

    // ---- 离线渲染 ----
    private IEnumerator RenderAll()
    {
        const int W = 1600, H = 640, Fps = 30;
        var dir = Env("VRCMOTION_FRAMES");
        var outDir = Env("VRCMOTION_OUT");
        if (float.TryParse(Env("VRCMOTION_TAU"), NumberStyles.Float, CultureInfo.InvariantCulture, out var t)) tau = t;
        var interp = Env("VRCMOTION_INTERP") == "1";
        var writeImages = Env("VRCMOTION_IMAGES") != "0";
        Directory.CreateDirectory(outDir);
        Time.captureFramerate = Fps;

        var rt = new RenderTexture(W, H, 24, RenderTextureFormat.ARGB32);
        var read = new Texture2D(W, H, TextureFormat.RGB24, false);
        var center = new Vector3(SkeletonOffsetX / 2f, 0.82f * sizeScale, 0f);
        var cams = new[] { MakeCam(center, 28f, rt, new Rect(0, 0, .5f, 1), sizeScale), MakeCam(center, -62f, rt, new Rect(.5f, 0, .5f, 1), sizeScale) };

        var summary = new StringBuilder();
        foreach (var file in Directory.GetFiles(dir, "*.jsonl").OrderBy(f => f, StringComparer.Ordinal))
        {
            var name = Path.GetFileNameWithoutExtension(file);
            var frames = File.ReadAllLines(file).Select(ParseFrame).Where(f => f != null).ToList();
            if (frames.Count == 0 || frames[0].Joints == null) { Fail("no raw joints in " + name); yield break; }
            var imgDir = Path.Combine(outDir, name);
            if (writeImages) Directory.CreateDirectory(imgDir);
            var pairs = NewPairs().Where(p => animator.GetBoneTransform(p.A) != null && animator.GetBoneTransform(p.B) != null).ToList();
            var oris = NewOris().Where(o => bindRot.ContainsKey(o.Bone)).ToList();

            // 第一帧先摆好，别从 T-pose 过渡
            target = frames[0].Params;
            foreach (var n in fbtNames) { target.TryGetValue(n, out var v); current[n] = v; animator.SetFloat(ParamPrefix + n, v); }
            for (int i = 0; i < 12; i++) yield return null;

            // 帧率在参数里（_fps），没有就是 ARDY 的 20
            var srcFps = frames[0].Params.TryGetValue("_fps", out var sf) && sf > 0 ? sf : 20f;
            var total = Mathf.FloorToInt((frames.Count - 1) / srcFps * Fps);
            for (int i = 0; i < total; i++)
            {
                var at = i / (float)Fps * srcFps;
                var ia = Mathf.Min(frames.Count - 1, Mathf.FloorToInt(at));
                var src = frames[ia];
                target = src.Params;
                if (interp)
                {
                    var next = frames[Mathf.Min(frames.Count - 1, ia + 1)].Params;
                    var frac = at - ia;
                    target = src.Params.ToDictionary(kv => kv.Key, kv => kv.Value + ((next.TryGetValue(kv.Key, out var nv) ? nv : kv.Value) - kv.Value) * frac);
                    src = frames[Mathf.Min(frames.Count - 1, Mathf.RoundToInt(at))];
                }
                ApplySmoothed(1f / 60f);
                ApplySmoothed(1f / 60f);
                var norm = Normalize(src.Joints);
                ShowSkeleton(norm);
                // batchmode 里 WaitForEndOfFrame 不会触发。协程恢复时已经过了上一帧的动画和约束，下一帧的动画还没开始
                yield return null;
                Measure(norm, pairs);
                MeasureOri(src, oris);
                if (writeImages)
                {
                    GL.Clear(true, true, Color.white);
                    foreach (var c in cams) c.Render();
                    RenderTexture.active = rt;
                    read.ReadPixels(new Rect(0, 0, W, H), 0, 0, false);
                    read.Apply(false);
                    RenderTexture.active = null;
                    File.WriteAllBytes(Path.Combine(imgDir, $"{i:D4}.jpg"), read.EncodeToJPG(88));
                }
            }
            var all = pairs.SelectMany(p => p.Errors).ToList();
            var row = string.Join(" ", pairs.Select(p => $"{p.Name}={Mean(p.Errors):F1}/{Pct(p.Errors, .95f):F0}"));
            var floor = floorHeights.Count > 0 ? $"floor={floorHeights.Min():F2}..{floorHeights.Max():F2}" : "";
            floorHeights.Clear();
            File.WriteAllText(Path.Combine(outDir, name + ".csv"), "i,avatarLowest,avatarHips,rawHips,rawLowest\n" + string.Join("\n", seriesRows) + "\n");
            seriesRows.Clear();
            var oriAll = oris.SelectMany(o => o.Errors).ToList();
            var oriRow = string.Join(" ", oris.Select(o => $"{o.Name}={Mean(o.Errors):F1}/{Pct(o.Errors, .95f):F0}"));
            var inside = headDepths.Count(d => d > 0f) * 100f / Mathf.Max(1, headDepths.Count);
            var extra = $"o.mean={Mean(oriAll):F1} o.p95={Pct(oriAll, .95f):F0} {oriRow} wrist={Mean(wristBendErrors):F1}/{Pct(wristBendErrors, .95f):F0} headClip={inside:F0}%/{(headDepths.Count > 0 ? headDepths.Max() : 0f):F2} handGap={Mean(handGapErrors):F1}cm minGap={(handGaps.Count > 0 ? handGaps.Min() : 0f):F2}/{(rawGaps.Count > 0 ? rawGaps.Min() : 0f):F2}";
            wristBendErrors.Clear();
            extra += footErrors.Count == 0 ? "" : $" footPitch={footErrors.Average(v => v.x):F1} footYaw={footErrors.Average(v => v.y):F1} footRoll={footErrors.Average(v => v.z):F1}";
            footErrors.Clear();
            handGapErrors.Clear();
            handGaps.Clear();
            rawGaps.Clear();
            headDepths.Clear();
            summary.AppendLine($"{name} frames={frames.Count} tau={tau:F2} mean={Mean(all):F1} p95={Pct(all, .95f):F0} {floor} | {row} | {extra}");
            Debug.Log($"[VRCMOTION] {name} mean={Mean(all):F1} p95={Pct(all, .95f):F0}");
        }
        File.WriteAllText(Path.Combine(outDir, "bone-error.txt"), summary.ToString());
        Debug.Log("[VRCMOTION] render done");
        EditorApplication.Exit(0);
    }

    private void MeasureOri(Frame src, List<OriPair> oris)
    {
        headDepths.Add(HeadDepth());
        if (src.Rots == null) return;
        var fl = src.Joints.Select(p => new Vector3(-p.x, p.y, p.z)).ToArray();
        var ac = fl[RUp] - fl[LUp];
        var rawYaw = Quaternion.Euler(0, Mathf.Atan2(ac.z, ac.x) * Mathf.Rad2Deg, 0);
        var mine = animator.GetBoneTransform(HumanBodyBones.RightUpperLeg).position - animator.GetBoneTransform(HumanBodyBones.LeftUpperLeg).position;
        var myYaw = Quaternion.Euler(0, Mathf.Atan2(mine.z, mine.x) * Mathf.Rad2Deg, 0);
        foreach (var o in oris)
            o.Errors.Add(Quaternion.Angle(myYaw * Delta(o.Bone), rawYaw * RawRot(src.Rots, o.Raw)));
        if (Env("VRCMOTION_DEBUG_FOOT") == "1" && footErrors.Count == 120)
        {
            var side = oris.First(x => x.Bone == HumanBodyBones.LeftFoot);
            var shinO = oris.First(x => x.Bone == HumanBodyBones.LeftLowerLeg);
            var fw = Vector3.ProjectOnPlane(BoneDir(HumanBodyBones.LeftFoot, HumanBodyBones.LeftToes), Vector3.right);
            var sh = BoneDir(HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot);
            var rawFw = fl[LToe] - fl[LFoot];
            var rawSh = (fl[LFoot] - fl[LLeg]).normalized;
            Debug.Log($"[VRCMOTION] foot debug: bone slope {Mathf.Asin(fw.normalized.y) * Mathf.Rad2Deg:F1} shin {sh:F3} angle {Vector3.Angle(sh, BoneDir(HumanBodyBones.LeftFoot, HumanBodyBones.LeftToes)):F1}; raw slope {Mathf.Asin(rawFw.normalized.y) * Mathf.Rad2Deg:F1} shin {rawSh:F3} angle {Vector3.Angle(rawSh, rawFw):F1}; delta foot {(myYaw * Delta(side.Bone)).eulerAngles:F1} raw foot {(rawYaw * RawRot(src.Rots, side.Raw)).eulerAngles:F1}; delta shin {(myYaw * Delta(shinO.Bone)).eulerAngles:F1} raw shin {(rawYaw * RawRot(src.Rots, shinO.Raw)).eulerAngles:F1}; FootUD {current["LFootUD"]:F2}");
        }
        // 脚差在哪个方向：转回脚自己的坐标看俯仰、朝向、侧翻
        foreach (var o in oris.Where(x => x.Bone == HumanBodyBones.LeftFoot || x.Bone == HumanBodyBones.RightFoot))
        {
            var d = Quaternion.Inverse(rawYaw * RawRot(src.Rots, o.Raw)) * (myYaw * Delta(o.Bone));
            var e = d.eulerAngles;
            footErrors.Add(new Vector3(Mathf.DeltaAngle(0f, e.x), Mathf.DeltaAngle(0f, e.y), Mathf.DeltaAngle(0f, e.z)));
        }
        // 手腕：手和前臂的夹角差多少。两边的手都算，取大的
        var worst = 0f;
        foreach (var w in new[]
        {
            (HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand, HumanBodyBones.LeftMiddleProximal, LFore, LHand, LHandEnd),
            (HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand, HumanBodyBones.RightMiddleProximal, RFore, RHand, RHandEnd),
        })
        {
            if (animator.GetBoneTransform(w.Item3) == null) continue;
            var a = Vector3.Angle(BoneDir(w.Item1, w.Item2), BoneDir(w.Item2, w.Item3));
            var b = Vector3.Angle(fl[w.Item5] - fl[w.Item4], fl[w.Item6] - fl[w.Item5]);
            worst = Mathf.Max(worst, Mathf.Abs(a - b));
        }
        wristBendErrors.Add(worst);

        // 两只手靠近时（原动作手腕相距 35 厘米内），手腕距离差多少。avatar 臂长和原动作不同，按比例算
        var armA = BoneDist(HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm) + BoneDist(HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand);
        var armR = Vector3.Distance(fl[LArm], fl[LFore]) + Vector3.Distance(fl[LFore], fl[LHand]);
        var gapRaw = Vector3.Distance(fl[LHand], fl[RHand]);
        var gapMine = BoneDist(HumanBodyBones.LeftHand, HumanBodyBones.RightHand);
        rawGaps.Add(gapRaw * armA / armR);
        handGaps.Add(gapMine);
        if (gapRaw < .35f) handGapErrors.Add(Mathf.Abs(gapMine - gapRaw * armA / armR) * 100f);
    }

    private static float Mean(List<float> v) => v.Count == 0 ? 0f : v.Average();
    private static float Pct(List<float> v, float p)
    {
        if (v.Count == 0) return 0f;
        var s = v.OrderBy(x => x).ToList();
        return s[Mathf.Min(s.Count - 1, Mathf.FloorToInt(s.Count * p))];
    }

    /// <summary>avatar 和原始动作各自去掉胯部朝向后，比骨骼方向。只比方向，身高比例不影响。</summary>
    private void Measure(Vector3[] norm, List<BonePair> pairs)
    {
        // 脚离地多高：最低的脚趾或脚踝。负的是穿地，正的是悬空。avatar 不随 HipsY 以外的东西动，所以直接看世界高度
        var low = float.MaxValue;
        foreach (var b in new[] { HumanBodyBones.LeftFoot, HumanBodyBones.RightFoot, HumanBodyBones.LeftToes, HumanBodyBones.RightToes })
        {
            var t = animator.GetBoneTransform(b);
            if (t != null) low = Mathf.Min(low, t.position.y);
        }
        floorHeights.Add(low);
        var hipsNow = animator.GetBoneTransform(HumanBodyBones.Hips).position;
        var lowestRaw = norm.Min(p => p.y);
        seriesRows.Add(string.Format(CultureInfo.InvariantCulture, "{0},{1:F3},{2:F3},{3:F3},{4:F3}", seriesRows.Count, low, hipsNow.y, norm[Hips].y, lowestRaw));

        var rUp = animator.GetBoneTransform(HumanBodyBones.RightUpperLeg).position;
        var lUp = animator.GetBoneTransform(HumanBodyBones.LeftUpperLeg).position;
        var across = rUp - lUp;
        var rot = Quaternion.Euler(0, Mathf.Atan2(across.z, across.x) * Mathf.Rad2Deg, 0);
        foreach (var p in pairs)
        {
            var mine = rot * (animator.GetBoneTransform(p.B).position - animator.GetBoneTransform(p.A).position);
            p.Errors.Add(Vector3.Angle(mine, norm[p.RawB] - norm[p.RawA]));
        }
    }

    private static Camera MakeCam(Vector3 center, float yawDeg, RenderTexture rt, Rect rect, float size)
    {
        var g = new GameObject("PreviewCam" + yawDeg);
        var c = g.AddComponent<Camera>();
        var dir = Quaternion.Euler(0, yawDeg, 0) * Vector3.forward;
        g.transform.position = center + (dir * 3.9f + Vector3.up * 0.35f) * Mathf.Max(1f, size);
        g.transform.LookAt(center);
        c.targetTexture = rt;
        c.rect = rect;
        c.fieldOfView = 36f;
        c.clearFlags = CameraClearFlags.SolidColor;
        c.backgroundColor = new Color(.93f, .93f, .92f);
        c.enabled = false;
        return c;
    }

    // ---- 实时 ----
    private void LiveCamera()
    {
        var g = new GameObject("PreviewLiveCam");
        var c = g.AddComponent<Camera>();
        c.clearFlags = CameraClearFlags.SolidColor;
        c.backgroundColor = new Color(.93f, .93f, .92f);
        c.fieldOfView = 36f;
        var center = new Vector3(SkeletonOffsetX / 2f, 0.82f * sizeScale, 0f);
        g.transform.position = center + (Quaternion.Euler(0, 20f, 0) * Vector3.forward * 3.9f + Vector3.up * 0.35f) * Mathf.Max(1f, sizeScale);
        g.transform.LookAt(center);
    }

    private IEnumerator Connect()
    {
        socket = new ClientWebSocket();
        cancel = new CancellationTokenSource();
        var task = socket.ConnectAsync(new Uri(serverUrl), cancel.Token);
        while (!task.IsCompleted) yield return null;
        if (task.IsFaulted || socket.State != WebSocketState.Open) { status = "cannot connect: " + (task.Exception?.GetBaseException().Message ?? socket.State.ToString()); yield break; }
        status = "connected";
        _ = Receive();
        liveStart = Time.realtimeSinceStartup;
        Send("{\"type\":\"prompt\",\"text\":\"a person stands still\"}");
    }

    private async System.Threading.Tasks.Task Receive()
    {
        var buf = new byte[1 << 17];
        var sb = new StringBuilder();
        try
        {
            while (socket.State == WebSocketState.Open)
            {
                sb.Clear();
                WebSocketReceiveResult r;
                do
                {
                    r = await socket.ReceiveAsync(new ArraySegment<byte>(buf), cancel.Token);
                    sb.Append(Encoding.UTF8.GetString(buf, 0, r.Count));
                } while (!r.EndOfMessage);
                var f = ParseFrame(sb.ToString());
                if (f != null) lock (inboxLock) inbox = f;
            }
        }
        catch (Exception e) when (!(e is OperationCanceledException)) { status = "disconnected: " + e.Message; }
        catch (OperationCanceledException) { }
    }

    private void Send(string json)
    {
        if (socket == null || socket.State != WebSocketState.Open) return;
        var b = Encoding.UTF8.GetBytes(json);
        _ = socket.SendAsync(new ArraySegment<byte>(b), WebSocketMessageType.Text, true, cancel.Token);
    }

    private void Update()
    {
        if (!live || animator == null || fbtNames == null)
        {
            // 自测模式下没连上也要退出，不能挂着
            if (live && !string.IsNullOrEmpty(Env("VRCMOTION_LIVE_SECONDS")) && Time.realtimeSinceStartup > 120f) { Debug.LogError("[VRCMOTION] FAIL live test never started: " + status); EditorApplication.Exit(1); }
            return;
        }
        Frame f;
        lock (inboxLock) { f = inbox; inbox = null; }
        if (f != null)
        {
            target = f.Params;
            if (f.Joints != null) ShowSkeleton(Normalize(f.Joints));
            liveFrames++;
        }
        ApplySmoothed(Time.deltaTime);

        // 自测：无窗口连服务器，收够几秒就报数退出
        if (liveStart >= 0f && float.TryParse(Env("VRCMOTION_LIVE_SECONDS"), NumberStyles.Float, CultureInfo.InvariantCulture, out var s) && Time.realtimeSinceStartup - liveStart > s)
        {
            var hand = animator.GetBoneTransform(HumanBodyBones.RightHand).position;
            Debug.Log($"[VRCMOTION] live test: frames {liveFrames} in {s:F0} s, status '{status}', right hand y {hand.y:F2}");
            EditorApplication.Exit(liveFrames > 0 ? 0 : 1);
        }
    }

    private void OnGUI()
    {
        if (!live) return;
        GUILayout.BeginArea(new Rect(10, 10, 560, 110), GUI.skin.box);
        GUILayout.Label(status);
        GUILayout.BeginHorizontal();
        promptText = GUILayout.TextField(promptText, GUILayout.Width(430));
        if (GUILayout.Button("Play")) Send("{\"type\":\"prompt\",\"text\":" + Quote(promptText) + "}");
        if (GUILayout.Button("Stop")) Send("{\"type\":\"stop\"}");
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        GUILayout.Label($"smoothing {tau:F2} s", GUILayout.Width(120));
        tau = GUILayout.HorizontalSlider(tau, 0f, 0.3f, GUILayout.Width(300));
        GUILayout.EndHorizontal();
        GUILayout.EndArea();
    }

    private static string Quote(string s)
    {
        var sb = new StringBuilder("\"");
        foreach (var c in s)
        {
            if (c == '"' || c == '\\') sb.Append('\\').Append(c);
            else if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4"));
            else sb.Append(c);
        }
        return sb.Append('"').ToString();
    }

    private void OnDestroy()
    {
        cancel?.Cancel();
        socket?.Dispose();
    }
}
#endif
