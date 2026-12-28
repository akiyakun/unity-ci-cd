# 次の機会に入れるもの

単独で入れるほどではないので、関係する変更をするときに一緒に入れるものです。入れたらここから消します。

## run_tests.py
* macOS では `kill_process_tree` が Unity 本体しか終了させない。`Popen(start_new_session=True)` で起動し `os.killpg` で終了させる。
* `tools/build/` のスクリプトで CI の Unity を起動するときは、Unity Search の索引作りが止まらない(`disable_search_indexing` を呼ぶのは `run_tests.py` だけ)。ビルドでも Unity が落ちるようなら、関数を共通の場所に移してビルド側からも呼ぶ。
