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
        (AssetDatabase の guid は Unity が .meta から読んだものなので同じになる。パッケージどうしで guid がぶつかって Unity が付け直したときなどは違いうる)
        - 並びとパスは、ツールと同じ順に PackageCache のフォルダを辿って作る(同じ guid が 2 つあれば先のもの)
        - guid は AssetDatabase から聞く(ファイルを読まない)。AssetDatabase が知らないもの(Samples~ など ~ の付いたフォルダの中)だけ .meta を読む
        - 鍵は PackageCache の中の名前の一覧。ツールは今の一覧と同じときだけ使う(違えば今までどおり .meta を読む)

        重いところ(フォルダを辿る・.meta を読む・書き出す)は別のスレッドで、AssetDatabase に聞くのはメインのスレッドで 1 フレームに少しずつ。
        batchmode(CI など)では何もしない。
    */
    [InitializeOnLoad]
    static class UnityYamlDiffPackageTable
    {
        // tools/unity_yaml_diff/core/guids.py の PKG_CACHE_UNITY・UNITY_TABLE_FORMAT と同じにする
        internal const string FileName = "unity_yaml_diff_packages_unity.json";
        internal const int Format = 1;

        const string ToolPath = "tools/unity_yaml_diff/unity_yaml_diff.py";
        const string WrittenKey = "UnityCICD.UnityYamlDiffPackageTable.Written";
        const string LogPrefix = "[unity-ci-cd] unity_yaml_diff のパッケージの表: ";
        const double SliceMs = 10; // 1 フレームで AssetDatabase に聞く時間の目安
        static readonly Regex MetaGuid = new Regex("^guid: ([0-9a-f]{32})", RegexOptions.Multiline);

        static Job job;
        static bool again;

        static UnityYamlDiffPackageTable()
        {
            if (Application.isBatchMode) return;

            // パッケージを足す・消す・版を変えるとドメインがリロードされるので、ここに来る。鍵が同じなら書かない
            EditorApplication.delayCall += Start;
            Events.registeredPackages += _ => EditorApplication.delayCall += Start;
        }

        class Entry
        {
            public string Path;      // リポジトリのいちばん上からのパス(.meta を取ったもの)
            public string AssetPath; // AssetDatabase のパス(Packages/<名前>/…)。パッケージでなければ null
            public string FullPath;  // .meta のフルパス
            public string Guid;
        }

        class Job
        {
            public string ProjectRoot;
            public string LastWritten;
            public List<(string name, string path)> Packages;

            public string GitDir;
            public string Top;
            public string CacheDir;
            public string KeyText;
            public List<string> Key;
            public List<Entry> Entries;
            public int Next;
            public bool Skip;
            public bool Written;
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

            string projectRoot = Path.GetFullPath(BuildUtility.GetRootPath());
            if (!File.Exists(Path.Combine(projectRoot, ToolPath))) return;

            var packages = new List<(string, string)>();
            foreach (var p in PackageInfo.GetAllRegisteredPackages())
            {
                if (!string.IsNullOrEmpty(p.resolvedPath)) packages.Add((p.name, p.resolvedPath));
            }

            job = new Job
            {
                ProjectRoot = projectRoot,
                LastWritten = SessionState.GetString(WrittenKey, ""),
                Packages = packages,
            };
            RunInBackground(job, Prepare);
            EditorApplication.update += Update;
        }

        static void Update()
        {
            var j = job;
            if (j == null || j.Busy) return;

            if (j.Step == 0 && !j.Skip) j.Step = 1;
            if (j.Step == 1)
            {
                // AssetDatabase はメインのスレッドでしか使えない。Unity が重くならないよう、1 フレームに少しずつ聞く
                var watch = Stopwatch.StartNew();
                while (j.Next < j.Entries.Count && watch.Elapsed.TotalMilliseconds < SliceMs)
                {
                    var e = j.Entries[j.Next++];
                    if (e.AssetPath != null) e.Guid = AssetDatabase.AssetPathToGUID(e.AssetPath, AssetPathToGUIDOptions.OnlyExistingAssets);
                }
                if (j.Next < j.Entries.Count) return;
                j.Step = 2;
                RunInBackground(j, Write);
                return;
            }

            EditorApplication.update -= Update;
            job = null;
            if (j.Written) SessionState.SetString(WrittenKey, j.KeyText);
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

        // (別のスレッド) git の場所を調べ、PackageCache を辿って .meta の一覧を作る
        static void Prepare(Job j)
        {
            j.Skip = true;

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

            j.Key = MakeKey(j.CacheDir, j.Top);
            j.KeyText = Format + "\n" + j.GitDir + "\n" + string.Join("\n", j.Key);
            if (j.KeyText == j.LastWritten && File.Exists(Path.Combine(j.GitDir, FileName))) return;

            // PackageCache のフォルダ名 → パッケージの名前。
            // Unity のパス(resolvedPath)は、git の返す実体のパスと違うことがある(シンボリックリンクなどで開いたとき)ので、両方と比べる
            var names = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            string cacheFull = TrimSeparator(Path.GetFullPath(j.CacheDir));
            string projectCache = TrimSeparator(Path.GetFullPath(Path.Combine(j.ProjectRoot, "Library", "PackageCache")));
            foreach (var (name, path) in j.Packages)
            {
                string full = TrimSeparator(Path.GetFullPath(path));
                string parent = Path.GetDirectoryName(full);
                if (string.Equals(parent, cacheFull, StringComparison.OrdinalIgnoreCase) || string.Equals(parent, projectCache, StringComparison.OrdinalIgnoreCase))
                {
                    names[Path.GetFileName(full)] = name;
                }
            }

            j.Entries = new List<Entry>();
            if (!Walk(j.CacheDir, j.Top + "/Library/PackageCache", null, names, j.Entries)) return;
            j.Skip = false;
        }

        // (別のスレッド) AssetDatabase が知らない .meta を読み、表を書き出す
        static void Write(Job j)
        {
            foreach (var e in j.Entries)
            {
                if (string.IsNullOrEmpty(e.Guid)) e.Guid = ReadMetaGuid(e.FullPath);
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

            var json = new StringBuilder(order.Count * 120);
            json.Append("{\"format\": ").Append(Format).Append(", \"key\": [");
            for (int i = 0; i < j.Key.Count; i++)
            {
                if (i > 0) json.Append(", ");
                AppendJsonString(json, j.Key[i]);
            }
            json.Append("], \"map\": {");
            for (int i = 0; i < order.Count; i++)
            {
                if (i > 0) json.Append(", ");
                AppendJsonString(json, order[i]);
                json.Append(": ");
                AppendJsonString(json, map[order[i]]);
            }
            json.Append("}}");

            j.Written = WriteAtomic(Path.Combine(j.GitDir, FileName), json.ToString());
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
        // リンクのフォルダ(シンボリックリンク・ジャンクションなど)があれば false(表を書かない)。
        // os.walk はシンボリックリンクには入らず、ジャンクションには入るが、ここでは見分けられないため(Unity が作る PackageCache には普通無い)。
        // names を渡すのは PackageCache のいちばん上のときだけ(すぐ下のフォルダがパッケージ)
        static bool Walk(string dir, string relative, string assetPath, Dictionary<string, string> names, List<Entry> entries)
        {
            var subDirs = new List<DirectoryInfo>();
            var found = new List<Entry>();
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
                    found.Add(new Entry
                    {
                        Path = relative + "/" + asset,
                        AssetPath = assetPath != null ? assetPath + "/" + asset : null,
                        FullPath = info.FullName,
                    });
                }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                // 読めないフォルダは、途中まで読めた分も含めて飛ばす(os.walk と同じ)
                return true;
            }
            entries.AddRange(found);

            foreach (var d in subDirs)
            {
                if ((d.Attributes & FileAttributes.ReparsePoint) != 0) return false;
                string childAsset = assetPath != null ? assetPath + "/" + d.Name
                    : names != null && names.TryGetValue(d.Name, out string package) ? "Packages/" + package
                    : null;
                if (!Walk(d.FullName, relative + "/" + d.Name, childAsset, null, entries)) return false;
            }
            return true;
        }

        // .meta の先頭から guid を読む(core/guids.py の meta_guid と同じ)
        static string ReadMetaGuid(string path)
        {
            try
            {
                var buffer = new byte[256];
                int length;
                using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    length = 0;
                    int n;
                    while (length < buffer.Length && (n = stream.Read(buffer, length, buffer.Length - length)) > 0) length += n;
                }
                var m = MetaGuid.Match(Encoding.UTF8.GetString(buffer, 0, length));
                return m.Success ? m.Groups[1].Value : null;
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                return null;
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
                File.WriteAllText(tmp, text, new UTF8Encoding(false));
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
