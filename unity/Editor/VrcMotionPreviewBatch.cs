// SPDX-License-Identifier: AGPL-3.0-only
#if UNITY_EDITOR
// 进 Play Mode 的入口。MotionPreview.cs 在 Play Mode 里读环境变量或 SessionState 决定做什么。
using System;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

[InitializeOnLoad]
public static class VrcMotionPreviewBatch
{
    static VrcMotionPreviewBatch()
    {
        EditorApplication.playModeStateChanged += s =>
        {
            if (s == PlayModeStateChange.EnteredEditMode) SessionState.EraseBool(MotionPreview.LiveKey);
        };
    }

    /// <summary>实时：选中 avatar（不选就用场景里带 VRCAvatarDescriptor 的那个），连 motion server。</summary>
    [MenuItem("Tools/VrcMotion/Live Preview")]
    public static void Live()
    {
        SessionState.SetBool(MotionPreview.LiveKey, true);
        EditorApplication.EnterPlaymode();
    }

    /// <summary>离线：Unity.exe -batchmode -executeMethod VrcMotionPreviewBatch.Render。不要 -nographics，不要 -quit。</summary>
    public static void Render()
    {
        var scene = Environment.GetEnvironmentVariable("VRCMOTION_SCENE");
        if (string.IsNullOrEmpty(scene)) { Debug.LogError("[VRCMOTION] FAIL VRCMOTION_SCENE not set"); EditorApplication.Exit(1); return; }
        EditorSceneManager.OpenScene(scene, OpenSceneMode.Single);
        EditorApplication.EnterPlaymode();
    }
}
#endif
