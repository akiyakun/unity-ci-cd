#if __USE_UNICICD_BUILDMENU__
using System.IO;
using System.Reflection;
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;

namespace UnityCICD.Editor
{
    public static class BuildMenu
    {
        public enum BuildMode
        {
            Debug,
            Release,
            AndroidMono,
        }

        public const string TopMenu = "App/";
        public const string BuildsMenu = TopMenu + "Builds/";
        public const string BuildsToolsMenu = BuildsMenu + "Tools/";

        // BuildMenu = 1000000 - 1010000
        public const int PriorityBuilds = 1000000;
        public const int PriorityTests = 1000100;
        public const int PriorityBottom = 1001000;

        #region Builds
#if UNITY_STANDALONE_WIN
        [MenuItem(BuildsMenu + "Windows Build...", false, PriorityBuilds + 1)]
        static void Windows_Build() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Current);
        [MenuItem(BuildsMenu + "Windows Build [Debug Preset]", false, PriorityBuilds + 2)]
        static void Windows_DebugBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Debug);
        [MenuItem(BuildsMenu + "Windows Build [Release Preset]", false, PriorityBuilds + 3)]
        static void Windows_ReleaseBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Release);
        [MenuItem(BuildsMenu + "Windows Build [Publish Preset]", false, PriorityBuilds + 4)]
        static void Windows_PublishBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Publish);
#endif

#if UNITY_STANDALONE_OSX
        [MenuItem(BuildsMenu + "macOS Build...", false, PriorityBuilds + 1)]
        static void macOS_Build() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Current);
        [MenuItem(BuildsMenu + "macOS Build [Debug Preset]", false, PriorityBuilds + 2)]
        static void macOS_DebugBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Debug);
        [MenuItem(BuildsMenu + "macOS Build [Release Preset]", false, PriorityBuilds + 3)]
        static void macOS_ReleaseBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Release);
        [MenuItem(BuildsMenu + "macOS Build [Publish Preset]", false, PriorityBuilds + 4)]
        static void macOS_PublishBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Publish);
#endif

#if UNITY_WEBGL
        [MenuItem(BuildsMenu + "WebGL Build...", false, PriorityBuilds + 1)]
        static void WebGL_Build() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Current);
        [MenuItem(BuildsMenu + "WebGL Build [Debug Preset]", false, PriorityBuilds + 2)]
        static void WebGL_DebugBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Debug);
        [MenuItem(BuildsMenu + "WebGL Build [Release Preset]", false, PriorityBuilds + 3)]
        static void WebGL_ReleaseBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Release);
        [MenuItem(BuildsMenu + "WebGL Build [Publish Preset]", false, PriorityBuilds + 4)]
        static void WebGL_PublishBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Publish);
#endif

#if UNITY_ANDROID
        [MenuItem(BuildsMenu + "Android Build...", false, PriorityBuilds + 1)]
        static void Android_Build() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Current);
        [MenuItem(BuildsMenu + "Android Build [Debug Preset]", false, PriorityBuilds + 2)]
        static void Android_DebugBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Debug);
        [MenuItem(BuildsMenu + "Android Build [Release Preset]", false, PriorityBuilds + 3)]
        static void Android_ReleaseBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Release);
        [MenuItem(BuildsMenu + "Android Build [Publish Preset]", false, PriorityBuilds + 4)]
        static void Android_PublishBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Publish);
#endif

#if UNITY_IOS
        [MenuItem(BuildsMenu + "iOS Build...", false, PriorityBuilds + 1)]
        static void iOS_Build() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Current);
        [MenuItem(BuildsMenu + "iOS Build [Debug Preset]", false, PriorityBuilds + 2)]
        static void iOS_DebugBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Debug);
        [MenuItem(BuildsMenu + "iOS Build [Release Preset]", false, PriorityBuilds + 3)]
        static void iOS_ReleaseBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Release);
        [MenuItem(BuildsMenu + "iOS Build [Publish Preset]", false, PriorityBuilds + 4)]
        static void iOS_PublishBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Publish);
#endif

#if UNITY_SWITCH
        [MenuItem(BuildsMenu + "Switch Build...", false, PriorityBuilds + 1)]
        static void Switch_Build() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Current);
        [MenuItem(BuildsMenu + "Switch Build [Debug Preset]", false, PriorityBuilds + 2)]
        static void Switch_DebugBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Debug);
        [MenuItem(BuildsMenu + "Switch Build [Release Preset]", false, PriorityBuilds + 3)]
        static void Switch_ReleaseBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Release);
        [MenuItem(BuildsMenu + "Switch Build [Publish Preset]", false, PriorityBuilds + 4)]
        static void Switch_PublishBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Publish);
#endif

#if UNITY_PS4
        [MenuItem(BuildsMenu + "PS4 Build...", false, PriorityBuilds + 1)]
        static void PS4_Build() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Current);
        [MenuItem(BuildsMenu + "PS4 Build [Debug Preset]", false, PriorityBuilds + 2)]
        static void PS4_DebugBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Debug);
        [MenuItem(BuildsMenu + "PS4 Build [Release Preset]", false, PriorityBuilds + 3)]
        static void PS4_ReleaseBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Release);
        [MenuItem(BuildsMenu + "PS4 Build [Publish Preset]", false, PriorityBuilds + 4)]
        static void PS4_PublishBuild() => PlatformBuildFactory.GetWindow().Initialize(CICDBuildMode.Publish);
#endif

        /*
        #if (UNITY_EDITOR && UNITY_ANDROID)
                [MenuItem(BuildsMenu + "Android Mono Build", false, PriorityBuilds + 80)]
                static void AndroidMonoBuild()
                {
                    var window = EditorWindow.GetWindow<BuildWindow>(true);
                    window.Initialize(BuildMode.AndroidMono);
                }

                [MenuItem(BuildsMenu + "Install (*.apk)", false, PriorityBuilds + 81)]
                public static void AndroidInstallAPK()
                {
                    var config = CICDConfig.Load();

                    string path = CICDBuilder.CreateLocationPathName(config,
                        CICDBuilder.GetWorkingBuildDirectory(true, BuildTarget.Android), BuildTarget.Android, true, "");
                    path = path.Replace(" ", "\\ ").Replace("(", "\\(").Replace(")", "\\)");

                    string cmd = string.Format("adb install -r \"\"{0}\"\"", path);

                    // string workDir = "/Users/akiya/local/opt/android-sdk/platform-tools";
                    string workDir = BuildUtility.GetRootPath();
                    if (0 == BuildUtility.DoConsoleCommand(cmd, workDir))
                    {
                        // FIXMW: idを外からちゃんと渡す
                        BuildUtility.DoConsoleCommand("adb shell am start -n com.akiyakun.prototype/com.unity3d.player.UnityPlayerActivity", workDir);
                    }

                    Debug.Log("AndroidInstallAPK Finish.");
                }
        #endif
        */

        // #if (UNITY_EDITOR && UNITY_IOS)
        //         [MenuItem(BuildsMenu + "Xcode build (*.ipa) [debug]", false, PriorityBuilds + 81)]
        //         static void build_ipa()
        //         {
        //             bool isDebug = true;
        //             string strMode = isDebug ? "debug" : "release";

        //             var builder = new CICDBuilder();
        //             builder.Build(isDebug, "", EditorUserBuildSettings.activeBuildTarget);

        //             string workDir = BuildUtility.GetRootPath() + "tools/build/";
        //             string proj_dir = string.Format("../../build/{0}/iOS/xcode/", strMode);

        //             BuildUtility.DoConsoleCommand(string.Format(
        //                 "python3 build_ipa.py -proj_dir \"{1}\" -archive_path '../../build/{0}/iOS/app.xcarchive' -ipa_plist 'ipa_adhoc.plist' -out_ipa_dir '../../build/{0}/iOS/ipa/' > ../../build/{0}_ios_ipa.log",
        //                 strMode, proj_dir), workDir);
        //         }
        // #endif

        [MenuItem(BuildsMenu + "Open Build Directory...", false, PriorityBuilds + 601)]
        static void OpenBuildDirectory()
        {
            System.Diagnostics.Process.Start($"{BuildUtility.GetRootPath()}build");
        }

        [MenuItem(BuildsMenu + "Cleanup", false, PriorityBuilds + 602)]
        static void Build_Cleanup()
        {
            if (EditorUtility.DisplayDialog("確認", "ビルドフォルダを全て削除しますがよろしいですか？", "OK", "Cancel"))
            {
                CICDBuilder.CleanupAllBuildDirectory();
                UnityEngine.Debug.Log("Cleanup finished.");
            }
        }

        #endregion


        #region Builds/Tools

        [MenuItem(BuildsToolsMenu + "Commit Info To Clipboard", false, PriorityBuilds + 101)]
        static void GitCommitInfoToClipboard()
        {
            GUIUtility.systemCopyBuffer = Git.GetCommitInfo();
        }

        #endregion


        // FIXME: テストは別に専用メニューを用意するほうがよさそう
        // #region Tests
        // [MenuItem(BuildsMenu + "Tests Run...", false, PriorityTests + 0)]
        // static void Tests_Run()
        // {
        //     // SymbolEditor.AddSymbol("__TESTS__", BuildTargetGroup.Standalone);
        //     // SymbolEditor.AddSymbol("__TESTS__", BuildTargetGroup.Standalone);

        //     if (EditorUtility.DisplayDialog("確認", "Test Runner を実行しますがよろしいですか？", "OK", "Cancel"))
        //     {
        //         // SymbolEditor.AddSymbol("__TESTS__", BuildTargetGroup.Standalone);
        //         Debug.Log("OK");
        //     }
        //     else
        //     {
        //         Debug.Log("Cancel");
        //     }

        // }
        // #endregion


        #region Menu
        public static void AddMenuItem(string name, string shortcut, bool isChecked, int priority, System.Action execute, System.Func<bool> validate)
        {
            var addMenuItemMethod = typeof(Menu).GetMethod("AddMenuItem", BindingFlags.Static | BindingFlags.NonPublic);
            addMenuItemMethod?.Invoke(null, new object[] { name, shortcut, isChecked, priority, execute, validate });
        }

        public static void AddSeparator(string name, int priority)
        {
            var addSeparatorMethod = typeof(Menu).GetMethod("AddSeparator", BindingFlags.Static | BindingFlags.NonPublic);
            addSeparatorMethod?.Invoke(null, new object[] { name, priority });
        }

        // CICDConfigファイルに設定してあるシーンをメニューに動的に追加
        // InitializeOnLoad のタイミングで呼び出すのを想定しています。
        // onBeforeOpenAdditiveScene: Additive のシーンを開く直前(保存の確認の後)に呼ばれる。
        //   Additive のシーンの前に開いておきたいシーンがあるプロジェクトで、そのシーンを開くのに使う。
        //   null なら何もしない。
        public static void SetupScenesMenuItem(int menuPriority, string menuRootName,
            System.Action<BuildSettingsScriptableObject.SceneInfo> onBeforeOpenAdditiveScene = null)
        {
            var config = CICDConfig.Load();
            int priority = menuPriority;

            // RequiredScene
            config.BuildSettings.CreateSortedRequiredSceneInfoList().ForEach(sceneInfo =>
            {
                if (sceneInfo.Type == BuildSettingsScriptableObject.SceneType.Separator)
                {
                    AddSeparator("Separator", priority += 10);
                }
                else if (string.IsNullOrEmpty(sceneInfo.SceneAssetPath) == false)
                {
                    AddSceneMenuItem(sceneInfo, ++priority, menuRootName, onBeforeOpenAdditiveScene);
                }
            });

            AddSeparator("Separator", priority += 10);

            // InAppDebugScene
            config.BuildSettings.CreateSortedInAppDebugSceneInfoList().ForEach(sceneInfo =>
            {
                if (sceneInfo.Type == BuildSettingsScriptableObject.SceneType.Separator)
                {
                    AddSeparator("Separator", priority += 10);
                }
                // シーンの参照が切れたもの(パスが空)はメニューに出さない(開けないため)
                else if (string.IsNullOrEmpty(sceneInfo.SceneAssetPath) == false)
                {
                    AddSceneMenuItem(sceneInfo, ++priority, menuRootName, onBeforeOpenAdditiveScene);
                }
            });
        }

        static void AddSceneMenuItem(BuildSettingsScriptableObject.SceneInfo sceneInfo, int priority, string menuRootName,
            System.Action<BuildSettingsScriptableObject.SceneInfo> onBeforeOpenAdditiveScene)
        {
            string name;
            if (string.IsNullOrEmpty(sceneInfo.Name))
            {
                name = Path.GetFileNameWithoutExtension(sceneInfo.SceneAssetPath);
            }
            else
            {
                name = sceneInfo.Name;
            }

            AddMenuItem($"{menuRootName}{name}", "", false, priority, () =>
            {
                if (EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
                {
                    if (sceneInfo.Type == BuildSettingsScriptableObject.SceneType.Single)
                    {
                        EditorSceneManager.OpenScene(sceneInfo.SceneAssetPath, OpenSceneMode.Single);
                    }
                    else if (sceneInfo.Type == BuildSettingsScriptableObject.SceneType.Additive)
                    {
                        onBeforeOpenAdditiveScene?.Invoke(sceneInfo);
                        var scene = EditorSceneManager.OpenScene(sceneInfo.SceneAssetPath, OpenSceneMode.Additive);
                        // sceneをアクティブにする
                        EditorSceneManager.SetActiveScene(scene);
                    }
                }
            }, null);
        }

        /* 現状未使用なのでコメントアウト
        static string GetScenePath(string sceneName)
        {
            var config = CICDConfig.Load();

            // RequiredScene
            {
                var array = config.BuildSettings.GetRequiredScenePathArray();
                for (int i = 0; i < array.Length; i++)
                {
                    if (array[i].IndexOf(sceneName) != -1) return array[i];
                }
            }

            // InAppDebugScene
            {
                var array = config.BuildSettings.GetInAppDebugScenePathArray();
                for (int i = 0; i < array.Length; i++)
                {
                    if (array[i].IndexOf(sceneName) != -1) return array[i];
                }
            }

            return null;
        }
        //*/
        #endregion


#if false
        // 作業用
        [MenuItem(BuildsMenu + "CommandLine Build", false, PriorityBottom)]
        static void CommandLineBuild()
        {
            CI.EditorDebug = true;
            CommandLineHelper.AddCommandLineArgs("--platform", "StandaloneWindows64");
            CommandLineHelper.AddCommandLineArgs("--buildmode", "Debug");
            CommandLineHelper.AddCommandLineArgs("--inappdebug");
            CI.Build();
        }
#endif

    }
}
#endif
