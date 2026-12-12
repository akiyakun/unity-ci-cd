using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using System.IO;
using System.Text;
using UnityEditor;

namespace UnityCICD.Editor
{
    public class Git
    {
        static string Call(string arg, bool removeNewLine = true)
        {
            string ret = BuildUtility.DoConsoleCommand("git", arg);

            if (removeNewLine)
            {
                // ret = ret.Replace(Environment.NewLine, "");
                ret = ret.Replace("\n", "");
                ret = ret.Replace("\r", "");
            }

            return ret;
        }

        public static string GetCommitInfo()
        {
            StringBuilder sb = new StringBuilder();

            sb.Append("Commit Info\n");

            // ビルド日時
            {
                var dateTime = DateTime.Now;
                sb.AppendFormat(
                    // 秒まであり
                    // "BuildDateTime: {0:D4}/{1:D2}/{2:D2} {3:D2}:{4:D2}:{5:D2}\n",
                    // dateTime.Year, dateTime.Month, dateTime.Day, dateTime.Hour, dateTime.Minute, dateTime.Second

                    "{0:D4}/{1:D2}/{2:D2} {3:D2}:{4:D2}",
                    dateTime.Year, dateTime.Month, dateTime.Day, dateTime.Hour, dateTime.Minute
                );
            }

            sb.Append(Environment.NewLine);

            try
            {
                // sb.Append($"branch - hash: {Call("rev-parse --abbrev-ref HEAD")} - {Call("rev-parse --short HEAD")}");
                sb.Append($"[{Call("rev-parse --abbrev-ref HEAD")}] {Call("rev-parse --short=7 HEAD")} - {Call("show -s --format=%s HEAD")}");
            }
            catch (Exception e)
            {
                Debug.LogWarning(e.Message);
            }

            return sb.ToString();
        }

        // WriteBuildInfoText() が作ったフォルダ(深い順)。DeleteBuildInfoText() で、空なら消す
        static readonly List<string> createdDirectories = new List<string>();

        public static void WriteBuildInfoText()
        {
            var config = CICDConfig.Load();
            var path = config.BuildSettings.AdditionalInfoSettings.BuildInfoTextPath;

            // 無かったフォルダを覚えておく(元からあるフォルダは、あとで消さない)
            // ここでは一覧を空にしない(DeleteBuildInfoText() の前にもう一度呼ばれても、最初に作ったフォルダを忘れないため)
            for (var directory = Path.GetDirectoryName(path);
                !string.IsNullOrEmpty(directory) && !Directory.Exists(directory);
                directory = Path.GetDirectoryName(directory))
            {
                createdDirectories.Add(directory);
            }

            // ディレクトリが存在しないとFile.WriteAllText()がエラーになる
            BuildUtility.CreateDirectory(path);

            File.WriteAllText(path, GetCommitInfo());
            AssetDatabase.Refresh();
        }

        public static void DeleteBuildInfoText()
        {
            var config = CICDConfig.Load();
            var path = config.BuildSettings.AdditionalInfoSettings.BuildInfoTextPath;

            // ビルドの後処理から呼ばれるので、失敗しても例外は外に出さない(外に出すと、続きの設定ファイルの書き戻しが行われない)
            try
            {
                BuildUtility.DeleteFileAndMeta(path);

                // WriteBuildInfoText() が作ったフォルダは、空なら .meta と一緒に消す(空のフォルダをプロジェクトに残さない)
                foreach (var directory in createdDirectories)
                {
                    if (!Directory.Exists(directory)) continue;
                    if (Directory.EnumerateFileSystemEntries(directory).Any()) break;

                    Directory.Delete(directory);
                    BuildUtility.DeleteFile(directory + ".meta");
                }
            }
            catch (Exception e)
            {
                Debug.LogWarning("[Build] Failed to delete BuildInfoText: " + e.Message);
            }
            createdDirectories.Clear();

            AssetDatabase.Refresh();
        }

        // デバッグテスト用
#if false
        [UnityEditor.MenuItem("App/GitTest/GetCommitInfo")]
        public static void Test_GetCommitInfo()
        {
            EditorUtility.DisplayDialog("GetCommitInfo()", GetCommitInfo(), "OK");
        }

        [UnityEditor.MenuItem("App/GitTest/WriteBuildInfoText")]
        public static void Test_WriteBuildInfoText() => WriteBuildInfoText();

        [UnityEditor.MenuItem("App/GitTest/DeleteBuildInfoText")]
        public static void Test_DeleteBuildInfoText() => DeleteBuildInfoText();
#endif
    }
}
