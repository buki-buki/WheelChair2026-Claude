"""タブレットとの接続が切れた原因を、ラズパイの Wi-Fi の状態から推定する（ログ用）

ラズパイがアクセスポイント（WheelchairAP）として動いているときだけ判定できる。
- タブレットが Wi-Fi の接続一覧にいない        → Wi-Fi が切れた
- 一覧にはいるが、しばらく電波のやり取りがない → 電波が届いていない
- 一覧にいて、電波のやり取りもある              → Wi-Fi は生きている（アプリ・画面・ブラウザ側で止まった）

ここでの判定は記録用。停止の判断には使わない（停止は ControlHub のウォッチドッグが原因によらず行う）。
"""

import re
import subprocess

import config

_IW = "/usr/sbin/iw"   # 一般ユーザーの PATH には入っていないので絶対パスで呼ぶ


def _run(args) -> str:
  try:
    return subprocess.run(args, capture_output=True, text=True, timeout=2.0).stdout
  except Exception:
    return ""


def is_ap_mode() -> bool:
  return "type AP" in _run([_IW, "dev", config.WIFI_INTERFACE, "info"])


def mac_of(ip: str):
  """IP アドレス → MAC アドレス（取れなければ None）"""
  m = re.search(r"lladdr ([0-9a-f]{2}(?::[0-9a-f]{2}){5})", _run(["ip", "neigh", "show", ip]))
  return m.group(1) if m else None


def _inactive_ms(mac: str):
  """その端末と最後に電波のやり取りをしてからの時間 [ms]。接続一覧にいなければ None"""
  out = _run([_IW, "dev", config.WIFI_INTERFACE, "station", "get", mac])
  m = re.search(r"inactive time:\s*(\d+)\s*ms", out)
  return int(m.group(1)) if m else None


def diagnose(mac) -> str:
  """切断直後に呼ぶ。原因の推定を文字列で返す"""
  if not is_ap_mode():
    return "不明（ラズパイがアクセスポイントとして動いていないため判定できません）"
  if mac is None:
    return "不明（タブレットの MAC アドレスが取れませんでした）"
  inactive = _inactive_ms(mac)
  if inactive is None:
    return "Wi-Fi 切断（タブレットがラズパイの Wi-Fi から外れました）"
  if inactive >= config.WIFI_INACTIVE_MS:
    return f"電波が届いていない可能性（Wi-Fi は接続扱いのまま {inactive} ms 無通信）"
  return (f"Wi-Fi はつながっています（{inactive} ms 前に通信あり）："
          "タブレットの画面・ブラウザ・操作画面の側で止まった可能性")
