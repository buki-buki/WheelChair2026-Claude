"""電動車椅子 制御プログラム（エントリポイント）

実行: python3 main.py
停止: Ctrl+C（SSH切断・systemdの停止でも安全に止まる）

自動起動（run.sh 経由）のときは出力がログファイルに書かれる。そのときは
- 各行の先頭に日時をつける
- 0.5秒ごとの状態表示は出さず、状態が変わったとき（と1分ごと）だけ書く
"""

import os
import signal
import sys
import threading
import time
from pathlib import Path


class _TimestampWriter:
  """ログファイルに書くとき、各行の先頭に日時をつける"""

  def __init__(self, stream):
    self._s = stream
    self._bol = True
    self._lock = threading.Lock()

  def write(self, text):
    with self._lock:
      out = []
      for part in text.splitlines(keepends=True):
        if self._bol:
          out.append(time.strftime("%Y-%m-%d %H:%M:%S "))
        out.append(part)
        self._bol = part.endswith("\n")
      self._s.write("".join(out))
      self._s.flush()
    return len(text)

  def flush(self):
    self._s.flush()

  def __getattr__(self, name):
    return getattr(self._s, name)


# 画面（SSH など）に出すときはそのまま。ファイルに書くときだけ日時をつける
INTERACTIVE = sys.stdout.isatty()
if not INTERACTIVE:
  sys.stdout = _TimestampWriter(sys.stdout)
  sys.stderr = _TimestampWriter(sys.stderr)

# lgpio の内部ファイルを作成できる場所に移動（旧コードと同じ）
os.chdir(Path.home())

import RPi.GPIO as GPIO

import config
from control import ControlHub, ControlLoop, MODE_NAME, Mode
from gamepad_input import GamepadInput
from motor import Wheel
from web_server import WebServer


def _make_encoders():
  """SPEED-OUT からの回転数取得。失敗しても走行はできるようにする"""
  if not config.ENCODER_ENABLED:
    return None
  try:
    from encoder import ENCODER
    enc_r = ENCODER(config.PIN_SPEED_R, ppr=config.ENCODER_PPR, gearRatio=config.GEAR_RATIO)
    enc_l = ENCODER(config.PIN_SPEED_L, ppr=config.ENCODER_PPR, gearRatio=config.GEAR_RATIO)
    return enc_r, enc_l
  except Exception as e:
    print("[encoder] 初期化に失敗したため、速度は出力%で表示します:", e)
    return None


def _start_camera():
  """後方カメラの映像配信。失敗しても走行はできるようにする"""
  if not getattr(config, "CAMERA_ENABLED", False):
    return None
  try:
    from camera import Camera
    cam = Camera()
    cam.start()
    return cam
  except Exception as e:
    print("[camera] 起動に失敗しました（走行はできます）:", e)
    return None


def _raise_interrupt(signum, frame):
  raise KeyboardInterrupt


LOG_STATUS_INTERVAL = 60.0   # ログファイルでは、状態が変わらなくてもこの秒数ごとに1行書く


def _status_key(s: dict):
  """ログに書くかどうかの判定に使う「状態の変化」（速度の細かな変化は含めない）"""
  return (s["mode"], s["stop_reason"], bool(s["pending"]), s["fault"],
          s["gamepad_connected"], s["gamepad_enabled"], s["tablet_connected"],
          s["duty_right"] != 0 or s["duty_left"] != 0)


def _print_status(s: dict):
  speed = (f"{s['speed_kmh']:+5.2f}km/h" if s["speed_kmh"] is not None
           else f"{s['speed_percent']:+6.1f}%")
  line = (f"[{MODE_NAME[Mode(s['mode'])]}] 速度 {speed} "
          f"(右 {s['duty_right']:+6.1f} / 左 {s['duty_left']:+6.1f}) "
          f"pad:{'○' if s['gamepad_connected'] else '×'}"
          f"{'(EN)' if s['gamepad_enabled'] else ''} "
          f"tab:{'○' if s['tablet_connected'] else '×'}")
  if s["pending"]:
    line += f" 切替待ち→{s['pending']['to']} 残り{s['pending']['remaining']}s"
  if s["stop_reason"]:
    line += f" | {s['stop_reason']}"
  print(line)


def main():
  # SSH切断(SIGHUP)・systemd停止(SIGTERM)でも finally を通って止まるようにする
  signal.signal(signal.SIGTERM, _raise_interrupt)
  signal.signal(signal.SIGHUP, _raise_interrupt)

  GPIO.setwarnings(False)
  GPIO.setmode(GPIO.BCM)

  right = Wheel("right", config.PIN_STARTSTOP_R, config.PIN_RUNBRAKE_R,
                config.PIN_DIR_R, config.PIN_PWM_R)
  left = Wheel("left", config.PIN_STARTSTOP_L, config.PIN_RUNBRAKE_L,
               config.PIN_DIR_L, config.PIN_PWM_L)

  encoders = _make_encoders()

  hub = ControlHub()
  loop = ControlLoop(hub, right, left, encoders)
  gamepad_in = GamepadInput(hub)
  web = WebServer(hub)

  loop.start()
  web.start()
  camera = _start_camera()
  last_print = 0.0
  last_key = None
  try:
    while loop.is_alive():
      gamepad_in.poll()

      now = time.monotonic()
      if INTERACTIVE:
        if now - last_print >= 0.5:
          last_print = now
          _print_status(hub.get_status())
      else:
        s = hub.get_status()
        key = _status_key(s)
        if key != last_key or now - last_print >= LOG_STATUS_INTERVAL:
          last_key = key
          last_print = now
          _print_status(s)

      time.sleep(0.02)
    print("制御ループが異常終了しました:", hub.fault)

  except KeyboardInterrupt:
    print("停止します")

  finally:
    loop.stop()
    loop.join(timeout=1.0)
    web.stop()
    right.close()
    left.close()
    gamepad_in.close()
    if encoders:
      for enc in encoders:
        enc.close()
      GPIO.cleanup([config.PIN_SPEED_R, config.PIN_SPEED_L])
    # モーター用のピンは cleanup しない（入力に戻すとドライバが ON と受け取るおそれがある）。
    # Wheel.close() で停止状態（START/RUN=HIGH、PWM=LOW）にした出力のまま終わる。
    # サービスで動かしているときは、終了直後に safe_pins.sh も同じ状態にする
    # カメラはモーターを止め終わってから片付ける（失敗しても停止処理には影響させない）
    if camera:
      try:
        camera.stop()
      except Exception as e:
        print("[camera] 停止時のエラー:", e)
    print("Exit")


if __name__ == "__main__":
  main()
