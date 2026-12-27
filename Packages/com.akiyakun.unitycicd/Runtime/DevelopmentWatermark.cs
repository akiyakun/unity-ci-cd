#nullable enable
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Scripting;

// どこからも参照されていないプロジェクトでも、ビルドで取り除かれて文字が出てしまわないようにする
[assembly: AlwaysLinkAssembly]

namespace UnityCICD
{
    // Development Build のとき画面の右下に出る「Development Build」の文字を、既定では出さないようにする
    // 文字の表示だけを変える。スクリプトのデバッグなど、Development Build の機能はそのまま使える
    // 出すときは、ビルドメニューの Show Watermark をオンにする(オプション ShowDevelopmentWatermark)
    static class DevelopmentWatermark
    {
#if !__SHOW_DEVELOPMENT_WATERMARK__
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSplashScreen)]
        static void Hide()
        {
            Watermark.showDeveloperWatermark = false;
        }
#endif
    }
}
#nullable restore
