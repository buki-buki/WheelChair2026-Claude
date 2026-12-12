"""接続してきた端末の時刻で、ラズパイの時計を合わせる

ラズパイには時計用の電池（RTC）がなく、アクセスポイントで動いている間はインターネットで
時刻を合わせられない。そのままだとログの日時がずれる（起動のたびに前回終了時刻付近に戻る）。
そこで、操作権を持つタブレットが接続時に送ってくる時刻を使って合わせる。

- 時刻の設定には /usr/local/sbin/wheelchair-settime を使う（setup_root.sh で一度だけ設置する）
- ずれが TIME_SYNC_THRESHOLD_SEC 秒未満なら何もしない
- 制御・ウォッチドッグは time.monotonic() を使っているので、時計を動かしても影響しない
"""

import subprocess
import threading
import time

import config

_HELPER = "/usr/local/sbin/wheelchair-settime"
_MIN_INTERVAL = 30.0   # 続けて何度も合わせないための間隔 [s]

_lock = threading.Lock()
_last_set = -_MIN_INTERVAL


def apply(epoch_ms, source: str):
  """端末の時刻（UNIX時刻・ミリ秒）でラズパイの時計を合わせる。時間がかかるので別スレッドから呼ぶ"""
  global _last_set
  if not getattr(config, "TIME_SYNC_ENABLED", False):
    return
  try:
    client = float(epoch_ms) / 1000.0
  except (TypeError, ValueError):
    return
  if client != client:   # NaN
    return

  diff = client - time.time()
  if abs(diff) < config.TIME_SYNC_THRESHOLD_SEC:
    return
  with _lock:
    now = time.monotonic()
    if now - _last_set < _MIN_INTERVAL:
      return
    _last_set = now

  try:
    r = subprocess.run(["sudo", "-n", _HELPER, str(int(round(client)))],
                       capture_output=True, text=True, timeout=5)
  except Exception as e:
    print(f"[time] 時刻合わせに失敗しました：{e!r}")
    return
  if r.returncode == 0:
    print(f"[time] {source} の時刻に合わせました（{diff:+.0f} 秒）→ {r.stdout.strip()}")
  else:
    msg = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["?"]
    print(f"[time] 時刻合わせに失敗しました：{msg[0]}（setup_root.sh を実行済みか確認してください）")
