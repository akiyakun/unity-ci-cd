#nullable enable
using System.Threading;
using UnityEngine;
using UnityEngine.Networking;

namespace UnityCICD
{
    // ビルド情報(ビルドの日時と Git のコミット情報)を、実行中に読む
    // ファイルは、ビルドのときに Git.WriteBuildInfoText() が書き出す(Publish のビルドでは書かない)
    // 書き出し先を BuildSettings の BuildInfoTextPath で変えたときは、ここでは読めない(実行中はビルドの設定を読めないため)
    public static class BuildInfo
    {
        public static string FilePath => Application.streamingAssetsPath + "/build_info.txt";

        // ビルド情報を読む。無いときは空文字
        // Editor でファイルが無いときは、EditorTextProvider の結果(今の Git の情報)を返す
        public static async Awaitable<string> LoadTextAsync(CancellationToken cancellationToken = default)
        {
            var text = await LoadFileTextAsync(FilePath, cancellationToken);
            if (cancellationToken.IsCancellationRequested) return "";

#if UNITY_EDITOR
            if (string.IsNullOrEmpty(text) && EditorTextProvider != null)
            {
                text = EditorTextProvider();
            }
#endif
            return text;
        }

        // ファイルの中身を読む。無いとき・読めないとき・キャンセルしたときは空文字(例外は投げない)
        // Android(jar:file://)・WebGL(http://)の StreamingAssets は File で読めないので、UnityWebRequest で読む
        public static async Awaitable<string> LoadFileTextAsync(string path, CancellationToken cancellationToken = default)
        {
            if (cancellationToken.IsCancellationRequested) return "";

            var uri = ToUri(path);
            if (uri == null) return "";

            using var request = UnityWebRequest.Get(uri);
            var operation = request.SendWebRequest();
            while (operation.isDone == false)
            {
                await Awaitable.NextFrameAsync();
                if (cancellationToken.IsCancellationRequested) return "";
            }

            // ファイルが無いのは普通のこと(Publish のビルド、Editor)なので、ログは出さない
            if (request.result != UnityWebRequest.Result.Success) return "";
            return request.downloadHandler.text;
        }

        // ファイルのパス(Windows・macOS・iOS など)を file:// の URI にする。すでに URI(jar:file://、http://)ならそのまま
        // 絶対パスでない(相対パス、空文字)ときは null
        static string? ToUri(string path)
        {
            if (path.Contains("://")) return path;
            if (System.Uri.TryCreate(path, System.UriKind.Absolute, out var uri) == false) return null;
            return uri.AbsoluteUri;
        }

#if UNITY_EDITOR
        // Editor で build_info.txt が無いときに使う、今のビルド情報を返す処理
        // Editor 用のアセンブリの BuildInfoEditorTextProvider が Git.GetCommitInfo() を設定する(Git は Editor 用なので、ここからは直接呼べない)
        public static System.Func<string>? EditorTextProvider { get; set; }
#endif
    }
}
#nullable restore
