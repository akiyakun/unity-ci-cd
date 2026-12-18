using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using UnityEditor;
using UnityEditor.PackageManager;
using UnityEngine;
using Debug = UnityEngine.Debug;
using PackageInfo = UnityEditor.PackageManager.PackageInfo;

namespace UnityCICD.Editor
{
    /*
        Unity を開いたとき・パッケージが変わったときに、Library/PackageCache の .meta の guid → パスの表を
        .git の中(<git-dir>/unity_yaml_diff_packages_unity.json)に書き出す。
        tools/unity_yaml_diff が、差分を出すたびに PackageCache の .meta を全部読まずに済むように(冷えたディスクでは数十秒〜数分かかる)。

        表の中身は、ツールが .meta を読んで作る表(core/guids.py の _pkg_scan)と 1 文字も変わらないようにする。
        - 並びとパスは、ツールと同じ順に PackageCache のフォルダを辿って作る(同じ guid が 2 つあれば先のもの)
        - guid は AssetDatabase から聞く(ファイルを読まない。Unity が .meta から読んだもの)。AssetDatabase が知らないもの(Samples~ など ~ の付いたフォルダの中)だけ .meta を読む
        - 鍵は PackageCache の中の名前の一覧。ツールは今の一覧と同じときだけ使う(違えば今までどおり .meta を読む)
        - 読めないフォルダ・.meta があったときは書かない(欠けた表を、パッケージが変わるまで使わせない)

        CICDSetup が tools/ をコピーした後に、Begin から始める(delayCall を待たない。Unity が裏にある(アクティブでない)間は、delayCall は前に出すまで呼ばれないため)。
        重いところ(git・フォルダを辿る・.meta を読む・書き出す)は別のスレッドで、AssetDatabase に聞くのはメインのスレッドで EditorApplication.update ごとに少しずつ
        (update は Unity が裏にあっても 1 秒に 10 回ほど呼ばれるので、裏のままでも進む)。
        今ある表の鍵が同じなら、フォルダを辿らずに終わる(メインのスレッドは使わない)。batchmode(CI など)では何もしない。
    */
    static class UnityYamlDiffPackageTable
    {
        // tools/unity_yaml_diff/core/guids.py の PKG_CACHE_UNITY・UNITY_TABLE_FORMAT と同じにする
        internal const string FileName = "unity_yaml_diff_packages_unity.json";
        internal const int Format = 1;

        const string ToolPath = "tools/unity_yaml_diff/unity_yaml_diff.py";
        const string LogPrefix = "[unity-ci-cd] unity_yaml_diff のパッケージの表: ";
        const double SliceMs = 10; // 1 フレームで AssetDatabase に聞く時間の目安
        static readonly Regex MetaGuid = new Regex("^guid: ([0-9a-f]{32})", RegexOptions.Multiline);
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);

        static Job job;
        static bool again;

        // CICDSetup から、ドメインのロードごとに 1 回呼ばれる(メインのスレッド)
        internal static void Begin()
        {
            if (Application.isBatchMode) return;

            // パッケージを足す・消す・版を変えるとドメインがリロードされて、ここにもう一度来る。鍵が同じなら書かない
            Events.registeredPackages += _ => Start();
            Start();
        }

        class Entry
        {
            public string Path;     // リポジトリのいちばん上からのパス(.meta を取ったもの)
            public string Package;  // PackageCache のすぐ下のフォルダの名前。PackageCache のすぐ下のファイルなら null
            public string Inner;    // パッケージのフォルダの中のパス
            public string FullPath; // .meta のフルパス
            public string Guid;
        }

        class Job
        {
            public string ProjectRoot;

            public string GitDir;
            public string Top;
            public string CacheDir;
            public List<string> Key;
            public string Header;
            public List<Entry> Entries;
            public Dictionary<string, string> Names; // PackageCache のフォルダの名前 → パッケージの名前
            public int Next;
            public bool Skip;
            public volatile bool Busy; // 別のスレッドで動いている
            public int Step;           // 0: 一覧を作る 1: AssetDatabase に聞く 2: 書き出す
        }

        static void Start()
        {
            if (job != null)
            {
                // 作っている途中にパッケージが変わった。終わったらもう一度
                again = true;
                return;
            }

            job = new Job { ProjectRoot = Path.GetFullPath(BuildUtility.GetRootPath()) };
            RunInBackground(job, Prepare);
            EditorApplication.update += Update;
        }

        static void Update()
        {
            var j = job;
            if (j == null || j.Busy) return;

            if (j.Step == 0 && !j.Skip)
            {
                // 作り直すときだけ、パッケージの一覧を取る(メインのスレッドでしか取れない)
                try
                {
                    j.Names = PackageNames(j);
                    j.Step = 1;
                }
                catch (Exception e)
                {
                    // 毎フレーム繰り返さないよう、今回は書かずに終わる(ツールが .meta を読む)
                    j.Skip = true;
                    Debug.LogWarning(LogPrefix + e.Message);
                }
            }
            if (j.Step == 1)
            {
                // AssetDatabase はメインのスレッドでしか使えない。Unity が重くならないよう、1 フレームに少しずつ聞く
                var watch = Stopwatch.StartNew();
                while (j.Next < j.Entries.Count && watch.Elapsed.TotalMilliseconds < SliceMs)
                {
                    var e = j.Entries[j.Next++];
                    if (e.Package != null && j.Names.TryGetValue(e.Package, out string name))
                    {
                        e.Guid = AssetDatabase.AssetPathToGUID("Packages/" + name + "/" + e.Inner, AssetPathToGUIDOptions.OnlyExistingAssets);
                    }
                }
                if (j.Next < j.Entries.Count) return;
                j.Step = 2;
                RunInBackground(j, Write);
                return;
            }

            EditorApplication.update -= Update;
            job = null;
            if (again)
            {
                again = false;
                Start();
            }
        }

        static void RunInBackground(Job j, Action<Job> action)
        {
            j.Busy = true;
            Task.Run(() =>
            {
                try
                {
                    action(j);
                }
                catch (ThreadAbortException)
                {
                    // ドメインのリロードで止められた。リロードの後にもう一度動く
                    return;
                }
                catch (Exception e)
                {
                    j.Skip = true;
                    Debug.LogWarning(LogPrefix + e.Message);
                }
                j.Busy = false;
            });
        }

        // (別のスレッド) git の場所を調べ、表が今のものでなければ、PackageCache を辿って .meta の一覧を作る
        static void Prepare(Job j)
        {
            j.Skip = true;
            if (!File.Exists(Path.Combine(j.ProjectRoot, ToolPath))) return;

            // ツールは、リポジトリのいちばん上のすぐ下のフォルダの Library/PackageCache だけを見る
            var r = UnityYamlDiffGitSetup.Run("git", "rev-parse --show-toplevel --absolute-git-dir --show-prefix", j.ProjectRoot);
            if (r == null || r.ExitCode != 0) return;
            string[] lines = r.Output.Split('\n');
            if (lines.Length < 3) return;
            string repoRoot = Path.GetFullPath(lines[0].Trim());
            j.GitDir = Path.GetFullPath(lines[1].Trim());
            string prefix = lines[2].Trim().TrimEnd('/');
            if (prefix == "" || prefix.Contains("/")) return;

            // ツールの表のパスは、フォルダの実際の名前(大文字・小文字も)で始まる
            j.Top = ActualName(repoRoot, prefix);
            if (j.Top == null) return;
            j.CacheDir = Path.Combine(repoRoot, j.Top, "Library", "PackageCache");
            if (!Directory.Exists(j.CacheDir)) return;

            // 今ある表の鍵が同じなら書かない(書き出しは置き換えなので、先頭が同じなら全体もそのときのもの)
            j.Key = MakeKey(j.CacheDir, j.Top);
            j.Header = MakeHeader(j.Key);
            if (StartsWith(Path.Combine(j.GitDir, FileName), j.Header)) return;

            j.Entries = new List<Entry>();
            if (!Walk(j.CacheDir, j.Top + "/Library/PackageCache", true, null, "", j.Entries)) return;
            j.Skip = false;
        }

        // (メインのスレッド) PackageCache のフォルダ名 → パッケージの名前。
        // Unity のパス(resolvedPath)は、git の返す実体のパスと違うことがある(シンボリックリンクなどで開いたとき)ので、両方と比べる
        static Dictionary<string, string> PackageNames(Job j)
        {
            var names = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            string cacheFull = TrimSeparator(Path.GetFullPath(j.CacheDir));
            string projectCache = TrimSeparator(Path.GetFullPath(Path.Combine(j.ProjectRoot, "Library", "PackageCache")));
            foreach (var p in PackageInfo.GetAllRegisteredPackages())
            {
                if (string.IsNullOrEmpty(p.resolvedPath)) continue;
                string full = TrimSeparator(Path.GetFullPath(p.resolvedPath));
                string parent = Path.GetDirectoryName(full);
                if (string.Equals(parent, cacheFull, StringComparison.OrdinalIgnoreCase) || string.Equals(parent, projectCache, StringComparison.OrdinalIgnoreCase))
                {
                    names[Path.GetFileName(full)] = p.name;
                }
            }
            return names;
        }

        // (別のスレッド) AssetDatabase が知らない .meta を読み、表を書き出す
        static void Write(Job j)
        {
            foreach (var e in j.Entries)
            {
                // 読めない .meta があれば書かない(ツールが .meta を読む)
                if (string.IsNullOrEmpty(e.Guid) && !TryReadMetaGuid(e.FullPath, out e.Guid)) return;
            }

            // 作っている間にパッケージが変わっていたら書かない(変わったあとにもう一度動く)
            var key = MakeKey(j.CacheDir, j.Top);
            if (!SameKey(key, j.Key)) return;

            // 同じ guid が 2 つあれば、ツールと同じく先に見つけた方
            var map = new Dictionary<string, string>();
            var order = new List<string>();
            foreach (var e in j.Entries)
            {
                if (string.IsNullOrEmpty(e.Guid) || map.ContainsKey(e.Guid)) continue;
                map[e.Guid] = e.Path;
                order.Add(e.Guid);
            }

            var json = new StringBuilder(j.Header, j.Header.Length + order.Count * 120);
            for (int i = 0; i < order.Count; i++)
            {
                if (i > 0) json.Append(", ");
                AppendJsonString(json, order[i]);
                json.Append(": ");
                AppendJsonString(json, map[order[i]]);
            }
            json.Append("}}");

            WriteAtomic(Path.Combine(j.GitDir, FileName), json.ToString());
        }

        // 鍵: PackageCache の中の名前(ファイルも)を「<プロジェクト>/Library/PackageCache|<名前>」にして並べたもの。ツールも同じものを作って比べる
        static List<string> MakeKey(string cacheDir, string top)
        {
            var key = new List<string>();
            foreach (string path in Directory.EnumerateFileSystemEntries(cacheDir))
            {
                key.Add(top + "/Library/PackageCache|" + Path.GetFileName(path));
            }
            key.Sort(StringComparer.Ordinal);
            return key;
        }

        // 表の map より前(format と鍵)
        static string MakeHeader(List<string> key)
        {
            var sb = new StringBuilder();
            sb.Append("{\"format\": ").Append(Format).Append(", \"key\": [");
            for (int i = 0; i < key.Count; i++)
            {
                if (i > 0) sb.Append(", ");
                AppendJsonString(sb, key[i]);
            }
            sb.Append("], \"map\": {");
            return sb.ToString();
        }

        // ファイルの先頭が text と同じか。無い・読めないときは false
        static bool StartsWith(string path, string text)
        {
            byte[] want = Utf8.GetBytes(text);
            try
            {
                using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    var buffer = new byte[want.Length];
                    int length = 0, n;
                    while (length < buffer.Length && (n = stream.Read(buffer, length, buffer.Length - length)) > 0) length += n;
                    if (length < want.Length) return false;
                    for (int i = 0; i < want.Length; i++)
                    {
                        if (buffer[i] != want[i]) return false;
                    }
                    return true;
                }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                return false;
            }
        }

        static bool SameKey(List<string> a, List<string> b)
        {
            if (a.Count != b.Count) return false;
            for (int i = 0; i < a.Count; i++)
            {
                if (a[i] != b[i]) return false;
            }
            return true;
        }

        static string TrimSeparator(string path) => path.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);

        // Python の os.walk と同じ順(フォルダの中のファイル → 中のフォルダを順に)。
        // 読めないフォルダがあれば false(表を書かない)。os.walk は黙って飛ばすが、ツールが読むときには読めるかもしれないため。
        // リンクのフォルダ(シンボリックリンク・ジャンクションなど)があっても false。
        // os.walk はシンボリックリンクには入らず、ジャンクションには入るが、ここでは見分けられないため(Unity が作る PackageCache には普通無い)。
        // top は PackageCache のいちばん上のとき(すぐ下のフォルダがパッケージ)
        static bool Walk(string dir, string relative, bool top, string package, string inner, List<Entry> entries)
        {
            var subDirs = new List<DirectoryInfo>();
            try
            {
                foreach (var info in new DirectoryInfo(dir).EnumerateFileSystemInfos())
                {
                    if (info is DirectoryInfo d)
                    {
                        subDirs.Add(d);
                        continue;
                    }
                    string name = info.Name;
                    if (!name.EndsWith(".meta", StringComparison.Ordinal)) continue;
                    string asset = name.Substring(0, name.Length - ".meta".Length);
                    entries.Add(new Entry
                    {
                        Path = relative + "/" + asset,
                        Package = package,
                        Inner = inner == "" ? asset : inner + "/" + asset,
                        FullPath = info.FullName,
                    });
                }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                return false;
            }

            foreach (var d in subDirs)
            {
                if ((d.Attributes & FileAttributes.ReparsePoint) != 0) return false;
                string childPackage = top ? d.Name : package;
                string childInner = top ? "" : inner == "" ? d.Name : inner + "/" + d.Name;
                if (!Walk(d.FullName, relative + "/" + d.Name, false, childPackage, childInner, entries)) return false;
            }
            return true;
        }

        // .meta の先頭から guid を読む(core/guids.py の meta_guid と同じ)。
        // 無くなっていたら true で guid は null(ツールも読めない)。それ以外で読めなければ false(ツールなら読めるかもしれない)
        static bool TryReadMetaGuid(string path, out string guid)
        {
            guid = null;
            try
            {
                var buffer = new byte[256];
                int length = 0, n;
                using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    while (length < buffer.Length && (n = stream.Read(buffer, length, buffer.Length - length)) > 0) length += n;
                }
                var m = MetaGuid.Match(Encoding.UTF8.GetString(buffer, 0, length));
                if (m.Success) guid = m.Groups[1].Value;
                return true;
            }
            catch (Exception e) when (e is FileNotFoundException || e is DirectoryNotFoundException)
            {
                return true;
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                return false;
            }
        }

        // 親のフォルダの中で、名前が同じ(大文字・小文字を区別しない)フォルダの実際の名前。同じ綴りがあればそれ
        static string ActualName(string parent, string name)
        {
            string found = null;
            foreach (string path in Directory.EnumerateDirectories(parent))
            {
                string n = Path.GetFileName(path);
                if (n == name) return n;
                if (found == null && string.Equals(n, name, StringComparison.OrdinalIgnoreCase)) found = n;
            }
            return found;
        }

        static void AppendJsonString(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }

        // 同じフォルダの一時ファイルに書いてから置き換える(core/cache_files.py の write_json と同じ)。ツールは古いか新しいかのどちらかを読む
        static bool WriteAtomic(string path, string text)
        {
            string tmp = Path.Combine(Path.GetDirectoryName(path), ".tmp." + Guid.NewGuid().ToString("N") + ".json");
            try
            {
                File.WriteAllText(tmp, text, Utf8);
                for (int i = 0; ; i++)
                {
                    try
                    {
                        if (File.Exists(path)) File.Replace(tmp, path, null);
                        else File.Move(tmp, path);
                        return true;
                    }
                    catch (Exception e) when ((e is IOException || e is UnauthorizedAccessException) && i < 10)
                    {
                        // ツールが読んでいる最中は置き換えられない(Windows)。少し待ってやり直す
                        Thread.Sleep(100);
                    }
                }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                return false;
            }
            finally
            {
                try
                {
                    if (File.Exists(tmp)) File.Delete(tmp);
                }
                catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
                {
                }
            }
        }
    }
}
