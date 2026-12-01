// SPDX-License-Identifier: AGPL-3.0-only
#if UNITY_EDITOR
// 无窗口跑一遍：打开场景，找到唯一的 avatar，第一次跑时清掉蓝图 ID（上传时算新 avatar，不覆盖原来的），
// 改名，装动作骨架，导出 muscle_ranges.json。结果写日志，由 -logFile 收。
// 环境变量：VRCMOTION_SCENE 场景路径，FBT_RANGES_PATH 导出位置。一个项目只放一个带骨架的 avatar。
using System;
using System.IO;
using System.Linq;
using ProjectGabriel.Editor;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

public static class VrcMotionBatch
{
    private const string Suffix = "_motion_test";

    private static Type FindType(string fullName) =>
        AppDomain.CurrentDomain.GetAssemblies().Select(a => a.GetType(fullName)).FirstOrDefault(t => t != null);

    public static void Run()
    {
        var code = 1;
        try
        {
            var scenePath = Environment.GetEnvironmentVariable("VRCMOTION_SCENE");
            if (string.IsNullOrEmpty(scenePath)) throw new Exception("VRCMOTION_SCENE not set");
            var scene = EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single);
            var descType = FindType("VRC.SDK3.Avatars.Components.VRCAvatarDescriptor");
            if (descType == null) throw new Exception("VRCAvatarDescriptor type not found");
            var roots = scene.GetRootGameObjects().Where(g => g.GetComponent(descType) != null).ToArray();
            Debug.Log($"[VRCMOTION] avatars in scene: {string.Join(", ", roots.Select(r => r.name))}");
            if (roots.Length != 1) throw new Exception($"expected 1 avatar, found {roots.Length}");
            var avatar = roots[0];
            var animator = avatar.GetComponent<Animator>();
            if (animator == null || !animator.isHuman) throw new Exception("avatar is not humanoid");

            var pmType = FindType("VRC.Core.PipelineManager");
            var pm = pmType != null ? avatar.GetComponent(pmType) : null;
            if (pm == null) throw new Exception("PipelineManager not found");
            var idField = pmType.GetField("blueprintId");
            // 名字还没有后缀就是第一次跑，这个 ID 属于原来的 avatar，清掉，否则上传会把它覆盖。
            // 有后缀说明是这个测试 avatar 自己的 ID，留着，否则每传一次多一个新 avatar
            var first = !avatar.name.EndsWith(Suffix);
            var oldId = (string)idField.GetValue(pm);
            Debug.Log($"[VRCMOTION] blueprint id: {(string.IsNullOrEmpty(oldId) ? "empty" : first ? "from the original, cleared" : "own, kept")}");
            if (first) idField.SetValue(pm, "");
            pmType.GetField("completedSDKPipeline")?.SetValue(pm, false);
            EditorUtility.SetDirty(pm);

            if (first) avatar.name += Suffix;
            Selection.activeGameObject = avatar;

            GabrielFBTRigBuilder.Build();
            var ranges = Environment.GetEnvironmentVariable("FBT_RANGES_PATH");
            if (string.IsNullOrEmpty(ranges)) throw new Exception("FBT_RANGES_PATH not set");
            GabrielFBTRigBuilder.ExportRanges();
            if (!File.Exists(ranges)) throw new Exception("muscle ranges not written");

            EditorSceneManager.MarkSceneDirty(scene);
            EditorSceneManager.SaveScene(scene);
            AssetDatabase.SaveAssets();

            var desc = avatar.GetComponent(descType);
            var so = new SerializedObject(desc);
            var prms = so.FindProperty("expressionParameters").objectReferenceValue;
            var cost = prms != null ? prms.GetType().GetMethod("CalcTotalCost")?.Invoke(prms, null) : null;
            Debug.Log($"[VRCMOTION] OK avatar={avatar.name} humanScale={animator.humanScale} paramCost={cost} blueprint='{idField.GetValue(pm)}'");
            code = 0;
        }
        catch (Exception e)
        {
            Debug.LogError($"[VRCMOTION] FAIL {e}");
        }
        EditorApplication.Exit(code);
    }
}
#endif
