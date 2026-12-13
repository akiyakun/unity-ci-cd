#nullable enable
using UnityEditor;

namespace UnityCICD.Editor
{
    // Editor で build_info.txt が無いときに出す今の Git の情報を、ランタイムの BuildInfo に渡す
    static class BuildInfoEditorTextProvider
    {
        static bool? isGitRepository;
        // Play のあいだの結果。git を何度も起動しないよう、Play を始めるたびに取り直す(ブランチを切り替えて Play し直したときに古くならないように)
        static string? cachedText;

        [InitializeOnLoadMethod]
        static void Initialize()
        {
            BuildInfo.EditorTextProvider = GetCommitInfo;
            EditorApplication.playModeStateChanged += OnPlayModeStateChanged;
        }

        static void OnPlayModeStateChanged(PlayModeStateChange state)
        {
            if (state == PlayModeStateChange.ExitingEditMode) cachedText = null;
        }

        // Git.GetCommitInfo() は、git が無いと Debug.LogError を出し(Play 中は Error Pause で止まる)、
        // Git 管理外のフォルダでは中身の無い行を返すので、先に Git 管理下か確かめて、そうでなければ空にする
        static string GetCommitInfo()
        {
            if (cachedText != null) return cachedText;

            isGitRepository ??= IsInsideGitWorkTree();
            cachedText = isGitRepository.Value ? Git.GetCommitInfo() : "";
            return cachedText;
        }

        // git のコマンドが使えて、今のフォルダ(プロジェクト)が Git の作業ツリーの中なら true
        static bool IsInsideGitWorkTree()
        {
            try
            {
                using var process = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("git", "rev-parse --is-inside-work-tree")
                {
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                });
                if (process == null) return false;

                // 出力を読まずに待つと、出力が多いときに止まるので、先に読み捨てる
                process.OutputDataReceived += (_, _) => { };
                process.ErrorDataReceived += (_, _) => { };
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();

                // 応答しないときに Play の開始が止まらないよう、待つ時間に上限を付ける
                if (process.WaitForExit(5000) == false)
                {
                    process.Kill();
                    return false;
                }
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
