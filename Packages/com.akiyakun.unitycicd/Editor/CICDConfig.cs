using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEditor;

namespace UnityCICD.Editor
{
    /*
        cicd_config.json
    */
    [System.Serializable]
    public class CICDConfig
    {
        public const string CurrentVersion = "1.2.10";
        public const string ConfigFile = "cicd_config.json";

        public string version;

        [System.Serializable]
        public class Environment
        {
            public string build_settings_path;

            public string unity_path;
            public string xcode_path;
            public string external_output_artifacts;
            public string notify_channel;
            public bool use_test;
        }
        public Environment environment;

        [System.Serializable]
        public class Runner
        {
            public string name;
            public string unity_path;
        }
        public List<Runner> runners;

        [System.Serializable]
        public class Jobs
        {
            public bool enable;
            // public string name;
            public string runner;

            public string platform;
            public bool cleanup_build;
            public string application_filename;
            public string job_name;
        }
        public List<Jobs> jobs;

        public BuildSettingsScriptableObject BuildSettings;

        public static CICDConfig Load()
        {
            string str = System.IO.File.ReadAllText(
                System.IO.Directory.GetCurrentDirectory() + "/" + CICDConfig.ConfigFile);
            CICDConfig ret = JsonUtility.FromJson<CICDConfig>(str);
            // Debug.Log(JsonUtility.ToJson(ret));

            // if (new Version(CurrentVersion) != new Version(ret.version))
            if (CurrentVersion != ret.version)
            {
                Debug.LogError(String.Format("{0} : Current v{1}, File v{2}", ConfigFile, CurrentVersion, ret.version));
            }

            // BuildSettings読み込み
            {
                var buildSettings = AssetDatabase.LoadAssetAtPath<BuildSettingsScriptableObject>(ret.environment.build_settings_path);
                Debug.Assert(buildSettings != null, "BuildSettings.asset ScriptableObjectを作成してください。\n「Assets > Create > App > CICD > BuildSettings」");

                // 必須シーンチェック
                Debug.Assert(buildSettings.RequiredSceneList != null && buildSettings.RequiredSceneList.Count > 0,
                    "BuildSettingsスクリプタブルオブジェクトにRequiredSceneListを設定してください。");
                if( buildSettings.RequiredSceneList != null)
                {
                    Debug.Assert(buildSettings.RequiredSceneList.Count > 0);
                    foreach (var sceneInfo in buildSettings.RequiredSceneList)
                    {
                        // Separatorは無視
                        if (sceneInfo.Type == BuildSettingsScriptableObject.SceneType.Separator) continue;
                        Debug.Assert(sceneInfo.SceneAsset != null, "Required scene is null reference");
                    }
                }

                // InAppDebugシーンチェック
                Debug.Assert(buildSettings.InAppDebugSceneList != null);
                if( buildSettings.InAppDebugSceneList != null)
                {
                    // Count 0でも許容
                    // Debug.Assert(buildSettings.InAppDebugSceneList.Count > 0);
                    foreach (var sceneInfo in buildSettings.InAppDebugSceneList)
                    {
                        // Separatorは無視
                        if (sceneInfo.Type == BuildSettingsScriptableObject.SceneType.Separator) continue;
                        // SceneAssetの参照が切れている場合はErrorを出す
                        if(sceneInfo.SceneAsset == null) Debug.LogError("InAppDebug scene is null reference");
                    }
                }

                ret.BuildSettings = buildSettings;
            }

            return ret;
        }
    }
}