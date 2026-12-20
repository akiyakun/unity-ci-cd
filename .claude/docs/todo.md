# 次の機会に入れるもの

単独で入れるほどではないので、関係する変更をするときに一緒に入れるものです。入れたらここから消します。

## run_tests.py
* macOS では `kill_process_tree` が Unity 本体しか終了させない。`Popen(start_new_session=True)` で起動し `os.killpg` で終了させる。
