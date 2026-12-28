import sys
import os
import re
import signal
import argparse
import json
import subprocess
import xml.etree.ElementTree as ElementTree


# 時間切れで run_tests.py が Unity を終了させたときの終了コード
TIMEOUT_EXIT_CODE = 124


# 制限時間(分)の既定値。run_tests.bat からは引数で渡せないので、CI の設定で変えるときは環境変数を使う
def default_timeout(env_name, minutes):
  value = os.environ.get(env_name, '').strip()
  if not value: return minutes
  try:
    return int(value)
  except ValueError:
    print("環境変数 {} が整数ではないので、{} 分にします: {}".format(env_name, minutes, value), flush=True)
    return minutes


# def load_cicd_config():

def parse_args():
  parser = argparse.ArgumentParser(description ='desc')

  parser.add_argument('--runner', type=str,
    help='Target runner name.', required=True)
  parser.add_argument('--testPlatform', type=str,
    help='Unity -testPlatform', required=True)
  # 複数指定可。run_tests.bat 経由だと cmd が ; で引数を分けるので、受け取った後に ; で連結して Unity に渡す
  parser.add_argument('--assemblyNames', type=str, nargs='+',
    help='Unity -assemblyNames', required=True)
  parser.add_argument('--skipImport', action='store_true',
    help='テスト前のインポートだけの起動を省略する')
  # CI のジョブのタイムアウト(GitLab の既定は 1 時間)より先に切れるようにしておく
  # ジョブのタイムアウトで打ち切られると Unity が残り、次のジョブが起動できなくなるため
  parser.add_argument('--importTimeout', type=int, default=default_timeout('CICD_IMPORT_TIMEOUT', 30),
    help='インポートだけの起動の制限時間(分)。0 で無制限。既定は環境変数 CICD_IMPORT_TIMEOUT、無ければ 30')
  parser.add_argument('--testTimeout', type=int, default=default_timeout('CICD_TEST_TIMEOUT', 20),
    help='テストの起動の制限時間(分)。0 で無制限。既定は環境変数 CICD_TEST_TIMEOUT、無ければ 20')
  # parser.add_argument('--override', action='store_true',
  #   help='既に存在する場合でも作成しなおす')

  return parser.parse_args()


# Unityのログの末尾を表示(全体はCIのartifactsに残す)
def print_log_tail(log_file):
  if not os.path.exists(log_file): return
  with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
    lines = f.readlines()
  print("---- {} (last 400 lines) ----".format(log_file))
  print(''.join(lines[-400:]))


# Unity が途中で終わったときに前回の結果を表示しないように、起動の前に消しておく
# ほかのプロセスがつかんでいて消せないときは、残ったファイルの更新時刻を返す(テストは続ける)
def remove_old_results(results_file):
  try:
    os.remove(results_file)
  except FileNotFoundError:
    pass
  except OSError as e:
    print("前回のテストの結果のファイルを消せませんでした: {}".format(e), flush=True)
    return os.path.getmtime(results_file)
  return None


# テストの結果(NUnit の XML)から、件数と落ちたテストの名前・メッセージを表示
# ログの末尾だけでは、どのテストが落ちたか分からないことがあるため
def print_test_summary(results_file, old_mtime=None, max_failures=50, max_lines=20, max_columns=1000):
  print("---- test results ----")
  if not os.path.exists(results_file) or os.path.getmtime(results_file) == old_mtime:
    print("テストの結果のファイルがありません(テストが最後まで動いていません): {}".format(results_file), flush=True)
    return
  try:
    root = ElementTree.parse(results_file).getroot()
  except (ElementTree.ParseError, OSError) as e:
    print("テストの結果のファイルを読めませんでした: {}".format(e), flush=True)
    return

  print("total: {}, passed: {}, failed: {}, inconclusive: {}, skipped: {}, duration: {}s".format(
    *(root.get(name, '?') for name in ('total', 'passed', 'failed', 'inconclusive', 'skipped', 'duration'))))

  # クラス全体の準備・片付け(OneTimeSetUp など)の失敗は test-suite に付く(UnityOneTimeSetUp では site が無いことがある)
  # 中のテストが落ちただけの test-suite(site が Child)、準備の失敗に巻き込まれたもの(site が Parent)、
  # 中断したときに親まで失敗になった test-suite(label が Cancelled)は除く
  failures = [
    node for node in root.iter()
    if node.tag in ('test-case', 'test-suite') and node.get('result') == 'Failed'
      and node.get('site') not in ('Child', 'Parent')
      and (node.tag == 'test-case' or node.get('label') != 'Cancelled')
  ]
  for node in failures[:max_failures]:
    print("[FAILED] {}".format(node.get('fullname') or node.get('name')))
    for tag in ('message', 'stack-trace'):
      lines = (node.findtext('failure/' + tag) or '').strip().splitlines()
      for line in lines[:max_lines]:
        print("    {}".format(line if len(line) <= max_columns else line[:max_columns] + "..."))
      if len(lines) > max_lines:
        print("    ...(残り {} 行)".format(len(lines) - max_lines))
  if len(failures) > max_failures:
    print("...(残り {} 件)".format(len(failures) - max_failures))
  if not failures and root.get('result', '').startswith('Failed'):
    print("落ちたテストを見つけられませんでした。結果のファイルを確認してください: {}".format(results_file))
  sys.stdout.flush()


# テストが最後まで動いて、落ちたテストが無かったか(結果のファイルと Unity のログの両方で確かめる)
# テストのあと、Unity が終了するときに落ちて、終了コードが 0 にならないことがあるため(Unity Search の索引作りのスレッドが残っているときなど)
def is_all_tests_passed(results_file, log_file, old_mtime=None):
  try:
    if os.path.getmtime(results_file) == old_mtime: return False
    root = ElementTree.parse(results_file).getroot()
    # 無視(Ignore)したテストがあると、落ちたテストが無くても全体の result は Passed にならない(Skipped:Ignored など)
    if root.get('result', 'Failed').startswith('Failed') or int(root.get('failed', '-1')) != 0 or int(root.get('total', '0')) < 1: return False
    with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
      return any('Test run completed. Exiting with code 0' in line for line in f)
  except (ElementTree.ParseError, OSError, ValueError):
    return False


# Unity.exe は子プロセス(シェーダーのコンパイラなど)を持つので、まとめて終了させる
def kill_process_tree(pid):
  if os.name == 'nt':
    subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
  else:
    os.kill(pid, signal.SIGKILL)


# 前のジョブで残った Unity(このプロジェクトを開いたまま)を終了させる
# 残っていると、別の Unity がプロジェクトを開いているので、起動してすぐ終了コード 1 で終わる
# 開発者の PC で開いているエディタを閉じないように、CI(環境変数 CI がある)の Windows のときだけ行う
def kill_stale_unity(project_path):
  if os.name != 'nt' or not os.environ.get('CI'): return
  try:
    result = subprocess.run(
      [
        'powershell', '-NoProfile', '-Command',
        "Get-CimInstance Win32_Process -Filter \"Name='Unity.exe'\" | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"
      ],
      capture_output=True, text=True, errors='replace', check=True
    )
    processes = json.loads(result.stdout) if result.stdout.strip() else []
  except Exception as e:
    print("Unity のプロセスを確認できませんでした: {}".format(e))
    return
  # 1 件だけのときは配列にならない
  if isinstance(processes, dict): processes = [processes]

  # コマンドラインにこのプロジェクトのパスがあるもの(別のプロジェクトのパスの先頭が一致しただけのものは除く)
  path_pattern = re.compile(re.escape(os.path.normcase(project_path)) + r'\\?(?=["\s]|$)')
  killed = []
  for process in processes:
    command_line = os.path.normcase((process.get('CommandLine') or '').replace('/', '\\'))
    if path_pattern.search(command_line):
      print("前のジョブで残った Unity を終了させます(PID {})".format(process['ProcessId']), flush=True)
      kill_process_tree(process['ProcessId'])
      killed.append(str(process['ProcessId']))

  # taskkill はプロセスが消えきる前に戻ることがあるので、プロジェクトのロックが外れるまで待つ
  if killed:
    subprocess.run(
      ['powershell', '-NoProfile', '-Command',
        'Wait-Process -Id {} -Timeout 30 -ErrorAction SilentlyContinue'.format(','.join(killed))],
      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


# Unity Search が起動のときに始める索引作りを止める
# CI では索引を使わない。作っている途中で Unity が終わったりスクリプトを読み込み直したりすると、
# 索引作りのスレッドとぶつかって Unity が落ちることがある
# 開発者の PC の設定(UserSettings/)を変えないように、CI(環境変数 CI がある)のときだけ行う
def disable_search_indexing(project_path):
  if not os.environ.get('CI'): return
  # 書いていない項目は Unity の既定の値になる(CI では検索の画面を使わないので、ほかの項目は残さない)
  settings_file = os.path.join(project_path, 'UserSettings', 'Search.settings')
  try:
    os.makedirs(os.path.dirname(settings_file), exist_ok=True)
    with open(settings_file, 'w', encoding='utf-8', newline='\n') as f:
      f.write('indexOnEditorStartup = false\n')
  except OSError as e:
    # 索引作りが始まるだけなので、テストは続ける
    print("Unity Search の索引作りを止める設定を書けませんでした: {}".format(e), flush=True)
    return
  print("Unity Search の索引作りを止めました: {}".format(settings_file), flush=True)


# Unity を起動して終了コードを返す。制限時間を過ぎたら Unity を終了させて TIMEOUT_EXIT_CODE を返す
def run_unity(command, timeout_minutes):
  process = subprocess.Popen(command)
  try:
    return_code = process.wait(timeout=timeout_minutes * 60 if timeout_minutes > 0 else None)
  except subprocess.TimeoutExpired:
    # 表示で失敗しても Unity が残らないように、先に終了させる
    kill_process_tree(process.pid)
    print("{} 分たっても Unity が終わらないので終了させました(テストやエディタの一時停止で止まった可能性があります)。".format(timeout_minutes), flush=True)
    try:
      process.wait(timeout=60)
    except subprocess.TimeoutExpired:
      print("Unity を終了させられませんでした(PID {})。Runner の PC で終了させてください。".format(process.pid), flush=True)
    return_code = TIMEOUT_EXIT_CODE
  print("return code: {}".format(return_code), flush=True)
  return return_code


if __name__ == "__main__":
  # 日本語以外の Windows などで、日本語の表示やログの文字が出力の文字コードに無くても落ちないようにする
  sys.stdout.reconfigure(errors='replace')
  args = parse_args()
  # if args.params is None: args.params = ''
  # src = os.path.abspath(args.src)
  # dest = os.path.abspath(args.dest)

  # if args.override and os.path.exists(dest):
  #   os.remove(dest)

  # モノレポかポリレポか判断
  up_pass = None
  if os.path.exists('../../../cicd_config.json'):
    up_pass = '../../../'
  elif os.path.exists('../../cicd_config.json'):
    up_pass = '../../'
  else:
    print("cicd_config.json not found.")
    sys.exit(1)

  # cicd_config.jsonからrunner情報を取得
  runner = None
  try:
    with open('{}cicd_config.json'.format(up_pass), 'r', encoding='utf-8') as f:
      cicd_config = json.load(f)
    # print(cicd_config['runners'])

    # name が args.runner の要素を取得(見つからない場合はNone)
    runner = next((r for r in cicd_config['runners'] if r['name'] == args.runner), None)
    if runner is None:
      print("runner '{}' not found in cicd_config.json.".format(args.runner))
      sys.exit(1)
    # print(runner['name'])
    # print(runner)
  except Exception as e:
    print(e)
    sys.exit(1)

  # Unityが見つからない場合はパスを表示して終了(Unityのバージョンを上げたときにcicd_config.jsonの更新漏れが多い)
  unity_path = runner['unity_path']
  if not os.path.exists(unity_path):
    print("Unity not found: {}".format(unity_path))
    print("cicd_config.json の runners > unity_path を確認してください。")
    sys.exit(1)

  project_path = os.path.abspath(up_pass)
  test_results = os.path.join(project_path, 'Logs', 'tests_results.xml')
  # WindowsのUnity.exeは -logFile - でも標準出力に出ないため、ファイルに書いて終了後に表示する
  log_file = os.path.join(project_path, 'Logs', 'unity_tests.log')
  import_log_file = os.path.join(project_path, 'Logs', 'unity_import.log')
  # Library/ と一緒に Logs/ も消された状態で起動されることがあるので作っておく
  os.makedirs(os.path.join(project_path, 'Logs'), exist_ok=True)

  kill_stale_unity(project_path)
  disable_search_indexing(project_path)
  old_results_mtime = remove_old_results(test_results)

  # インポートだけ先に済ませる
  # Library/ が空の初回は、インポートの後処理でシーンが変更扱いになり、
  # -runTests の開始時に保存確認のダイアログで止まる(終了コード3)ことがあるため
  if not args.skipImport:
    print("---- import ----", flush=True)
    import_code = run_unity(
      [
        unity_path,
        '-projectPath', project_path,
        '-forgetProjectPath',
        '-batchmode',
        '-quit',
        '-logFile', import_log_file
      ],
      args.importTimeout
    )

    # インポートに失敗したらテストは実行しない
    if import_code != 0:
      print_log_tail(import_log_file)
      print("インポート段階で失敗しました(終了コード {})。テストは実行していません。".format(import_code))
      sys.exit(import_code)

  # Unityで実行
  print("---- tests ----", flush=True)
  # Unity -runTests の終了コード: 2=テスト失敗, 3=実行エラー
  return_code = run_unity(
    [
      unity_path,
      # "/Applications/Unity/Hub/Editor/6000.0.50f1-x86_64/Unity.app/Contents/MacOS/Unity",
      # '-projectPath', "C:/local/dev/itomon/survivors/survivors",
      '-projectPath', project_path,
      '-forgetProjectPath',
      '-batchmode',
      '-runTests',
      # '-testPlatform', 'PlayMode',
      '-testPlatform', args.testPlatform,
      # '-playerHeartbeatTimeout', '1',
      # '-assemblyNames', 'Project.Tests',
      '-assemblyNames', ';'.join(name for name in args.assemblyNames if name),
      #'-testCategory', 'Project.Tests',
      # '-testResults', '../../../build/tests_playmode_results.xml',
      '-testResults', test_results,
      '-logFile', log_file
    ],
    args.testTimeout
  )

  print_log_tail(log_file)
  print_test_summary(test_results, old_results_mtime)

  if return_code != 0:
    # 時間切れは、テストが通っていても失敗のまま(Unity が終わらない問題を見逃さないように)
    if return_code == TIMEOUT_EXIT_CODE or not is_all_tests_passed(test_results, log_file, old_results_mtime):
      sys.exit(return_code)
    print("==== 警告 ====")
    print("テストは全部通ったが、Unity が終了時に落ちた(終了コード {})。テストは成功とみなします。".format(return_code))
    print("==============", flush=True)

  print("complate.")
  sys.exit(0)
