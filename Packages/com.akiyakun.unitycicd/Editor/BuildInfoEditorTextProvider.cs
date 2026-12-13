#nullable enable
using UnityEditor;

namespace UnityCICD.Editor
{
    // Editor で build_info.txt が無いときに出す今の Git の情報を、ランタイムの BuildInfo に渡す
    static class BuildInfoEditorTextProvider
    {
        static bool? isGitAvailable;

        [InitializeOnLoadMethod]
        static void Initialize()
        {
            BuildInfo.EditorTextProvider = GetCommitInfo;
        }

        // Git.GetCommitInfo() は、git が無いと Debug.LogError を出す(Play 中は Error Pause で止まる)ので、
        // 先に git を使えるか確かめて、使えなければ空にする
        static string GetCommitInfo()
        {
            isGitAvailable ??= CanRunGit();
            return isGitAvailable.Value ? Git.GetCommitInfo() : "";
        }

        static bool CanRunGit()
        {
            try
            {
                using var process = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("git", "--version")
                {
                    UseShellExecute = false,
                    CreateNoWindow = true,
                });
                if (process == null) return false;

                // 応答しないときに Play の開始が止まらないよう、待つ時間に上限を付ける
                if (process.WaitForExit(5000) == false) return false;
                return process.ExitCode == 0;
            }
            catch (System.Exception)
            {
                return false;
            }
        }
    }
}
#nullable restore
