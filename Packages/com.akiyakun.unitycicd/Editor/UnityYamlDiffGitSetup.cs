using System;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using UnityEditor;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace UnityCICD.Editor
{
    /*
        Unity を開いたときに、tools/unity_yaml_diff を git の textconv(diff.unityyaml)に登録する。
        使い方と設定の中身は External~/tools/unity_yaml_diff/README.md の「設定」。
    */
    [InitializeOnLoad]
    static class UnityYamlDiffGitSetup
    {
        const string DoneKey = "UnityCICD.UnityYamlDiffGitSetup.Done";
        const string ToolPath = "tools/unity_yaml_diff/unity_yaml_diff.py";
        const string LogPrefix = "[unity-ci-cd] unity_yaml_diff の git の設定: ";
        const int TimeoutMs = 10000;
        static readonly string[] ProjectTables = { "unity_yaml_diff_rules.json", "unity_yaml_diff_names.json" };
        // 別のスレッドから Application を読まないよう、先に読んでおく
        static readonly RuntimePlatform Platform = Application.platform;

        static string startProjectRoot;
        static volatile bool finished;

        static UnityYamlDiffGitSetup()
        {
            if (Application.isBatchMode || SessionState.GetBool(DoneKey, false)) return;

            // CICDSetup が tools/ をコピーした後に動かす
            startProjectRoot = BuildUtility.GetRootPath();
            EditorApplication.delayCall += Start;
        }

        static void Start()
        {
            // Unity の起動を止めないよう、別のスレッドで動かす
            Task.Run(() =>
            {
                try
                {
                    Setup(startProjectRoot);
                }
                catch (ThreadAbortException)
                {
                    // ドメインのリロードで止められた。終わった印を付けないので、リロードの後にもう一度動かす
                    return;
                }
                catch (Exception e)
                {
                    Debug.LogWarning(LogPrefix + e.Message);
                }
                finished = true;
            });
            EditorApplication.update += WaitFinished;
        }

        // SessionState はメインのスレッドで書く
        static void WaitFinished()
        {
            if (!finished) return;
            EditorApplication.update -= WaitFinished;
            SessionState.SetBool(DoneKey, true);
        }

        static void Setup(string projectRoot)
        {
            projectRoot = Path.GetFullPath(projectRoot);
            if (!File.Exists(Path.Combine(projectRoot, ToolPath))) return;

            // リポジトリのいちばん上と、そこから Unity プロジェクトまでのパス(/ 区切り、最後に /。いちばん上なら空)。
            // パスを文字列で比べないのは、シンボリックリンクなどで開いたときに、git が実体のパスを返すことがあるため
            var top = Run("git", "rev-parse --show-toplevel --show-prefix", projectRoot);
            if (top == null || top.ExitCode != 0 || top.Output == "")
            {
                Debug.LogWarning(LogPrefix + "git が無いか、リポジトリの外なので入れませんでした" + (string.IsNullOrEmpty(top?.Error) ? "" : $": {top.Error}"));
                return;
            }
            string[] topLines = top.Output.Split('\n');
            string repoRoot = Path.GetFullPath(topLines[0].Trim());
            string relative = topLines.Length > 1 ? topLines[1].Trim() : "";

            // 入れたくない PC 用のスイッチ
            if (Git(repoRoot, "config --bool unityyaml.autosetup") == "false") return;

            // 人が自分で入れた別の textconv は上書きしない
            string current = Git(repoRoot, "config diff.unityyaml.textconv") ?? "";
            if (current != "" && !current.Contains("unity_yaml_diff.py")) return;

            string python = FindPython(out bool storeOnly);
            if (python == null)
            {
                string reason = storeOnly
                    ? "Microsoft Store の Python は使えません。python.org の Python 3.9 以上を入れてください"
                    : (Platform == RuntimePlatform.WindowsEditor
                        ? "Python 3.9 以上が見つかりません(py -3 か python で動くようにしてください)"
                        : "Python 3.9 以上が見つかりません(python3 で動くようにしてください)");
                // 前に入れた設定の Python が無くなっていたら、textconv が失敗して Fork が固まって見えるので外す
                if (current != "" && PythonOf(current) is string old && !File.Exists(old))
                {
                    var r = Run("git", "config --local --unset diff.unityyaml.textconv", repoRoot);
                    reason += r != null && r.ExitCode == 0 ? "。前の設定(無くなった Python)は外しました" : "。前の設定が残っています";
                }
                Debug.LogWarning(LogPrefix + reason);
                return;
            }

            string key = MakeKey(repoRoot, projectRoot, relative);
            string command = $"\"{python}\" -B {ShellWord(relative + ToolPath)} --key {key} --textconv";

            if (current != command)
            {
                SetConfig(repoRoot, "diff.unityyaml.textconv", command);
            }
            if (Git(repoRoot, "config --bool diff.unityyaml.cachetextconv") != "true")
            {
                SetConfig(repoRoot, "diff.unityyaml.cachetextconv", "true");
            }
        }

        // 自動で入れた形("Python のパス" …)の textconv の Python のパス。違う形なら null
        static string PythonOf(string command)
        {
            if (!command.StartsWith("\"")) return null;
            int end = command.IndexOf('"', 1);
            return end > 1 ? command.Substring(1, end - 1) : null;
        }

        // 鍵 = tools の版 - プロジェクトの表の中身の短いハッシュ(表が無ければ版だけ)。変わると git が textconv のキャッシュを作り直す
        static string MakeKey(string repoRoot, string projectRoot, string relative)
        {
            string versionFile = Path.Combine(projectRoot, CICDSetup.VersionFile);
            string version = File.Exists(versionFile) ? File.ReadAllText(versionFile).Trim() : CICDConfig.CurrentVersion;
            version = Regex.Replace(version, "[^0-9A-Za-z._-]", "");
            if (version == "") version = CICDConfig.CurrentVersion;

            // 表はリポジトリのいちばん上と Unity プロジェクトのいちばん上から読む(unity_yaml_diff と同じ)
            var data = new StringBuilder();
            var dirs = relative == "" ? new[] { projectRoot } : new[] { repoRoot, projectRoot };
            foreach (string dir in dirs)
            {
                foreach (string name in ProjectTables)
                {
                    string path = Path.Combine(dir, name);
                    if (!File.Exists(path)) continue;
                    // どの PC でも同じ鍵になるよう、絶対パスと改行の違い(autocrlf)は入れない
                    string label = (dir == repoRoot ? "" : relative) + name;
                    data.Append(label).Append('\n').Append(File.ReadAllText(path).Replace("\r", "")).Append('\0');
                }
            }
            if (data.Length == 0) return version;

            using (var sha1 = SHA1.Create())
            {
                byte[] hash = sha1.ComputeHash(Encoding.UTF8.GetBytes(data.ToString()));
                return version + "-" + BitConverter.ToString(hash, 0, 4).Replace("-", "").ToLowerInvariant();
            }
        }

        // Python 3.9 以上を実際に動かして、本当の実行ファイルのフルパス(/ 区切り)を返す。無ければ null(storeOnly: Microsoft Store の Python だけがあった)
        static string FindPython(out bool storeOnly)
        {
            storeOnly = false;
            var candidates = Platform == RuntimePlatform.WindowsEditor
                ? new[] { ("py", "-3 "), ("python", "") }
                : new[] { ("python3", "") };
            const string script = "\"import sys;print(int(sys.version_info >= (3, 9)));print(sys.executable)\"";
            foreach (var (exe, args) in candidates)
            {
                var r = Run(exe, args + "-c " + script, null);
                if (r == null || r.ExitCode != 0) continue;
                string[] lines = r.Output.Split('\n');
                if (lines.Length < 2 || lines[0].Trim() != "1") continue;
                string path = lines[1].Trim().Replace('\\', '/');
                if (path == "") continue;
                // Microsoft Store の python(WindowsApps)は、git の sh から動かないことがある
                if (path.IndexOf("/WindowsApps/", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    storeOnly = true;
                    continue;
                }
                // sh の "…" の中で意味を持つ文字があるパスは使わない
                if (path.IndexOfAny(new[] { '"', '$', '`' }) >= 0) continue;
                if (!File.Exists(path)) continue;
                storeOnly = false;
                return path;
            }
            return null;
        }

        // sh の 1 語にする(普通の文字だけならそのまま)
        static string ShellWord(string s)
        {
            if (Regex.IsMatch(s, "^[0-9A-Za-z._/-]+$")) return s;
            return "'" + s.Replace("'", "'\\''") + "'";
        }

        static void SetConfig(string repoRoot, string name, string value)
        {
            var r = Run("git", $"config --local {name} {QuoteArgument(value)}", repoRoot);
            if (r == null || r.ExitCode != 0)
            {
                Debug.LogWarning(LogPrefix + $"git config {name} に失敗しました: {r?.Error}");
            }
        }

        // git の出力(1 行目)。失敗したら null
        static string Git(string workDir, string args)
        {
            var r = Run("git", args, workDir);
            return r != null && r.ExitCode == 0 ? r.Output : null;
        }

        internal class Result
        {
            public int ExitCode;
            public string Output;
            public string Error;
        }

        // コマンドを動かす。起動できない・時間切れのときは null(UnityYamlDiffPackageTable も使う)
        internal static Result Run(string fileName, string arguments, string workDir)
        {
            var info = new ProcessStartInfo(fileName, arguments)
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            if (workDir != null) info.WorkingDirectory = workDir;
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            info.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";

            try
            {
                using (var process = Process.Start(info))
                {
                    var output = process.StandardOutput.ReadToEndAsync();
                    var error = process.StandardError.ReadToEndAsync();
                    if (!process.WaitForExit(TimeoutMs))
                    {
                        try { process.Kill(); } catch { }
                        return null;
                    }
                    return new Result { ExitCode = process.ExitCode, Output = output.Result.Trim(), Error = error.Result.Trim() };
                }
            }
            catch
            {
                return null;
            }
        }

        // Windows のコマンドラインの 1 つの引数にする(" と、その前の \ をエスケープする)
        static string QuoteArgument(string s)
        {
            var sb = new StringBuilder("\"");
            int backslashes = 0;
            foreach (char c in s)
            {
                if (c == '\\')
                {
                    backslashes++;
                    continue;
                }
                if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                }
                else
                {
                    sb.Append('\\', backslashes);
                }
                backslashes = 0;
                sb.Append(c);
            }
            sb.Append('\\', backslashes * 2);
            sb.Append('"');
            return sb.ToString();
        }
    }
}
