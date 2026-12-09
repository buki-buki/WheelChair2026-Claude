"""電動車椅子 制御プログラム（エントリポイント）

実行: python3 main.py
停止: Ctrl+C（SSH切断・systemdの停止でも安全に止まる）
"""

import os
import signal
import time
from pathlib import Path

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


def _print_status(hub: ControlHub):
  s = hub.get_status()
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
  try:
    while loop.is_alive():
      gamepad_in.poll()

      now = time.monotonic()
      if now - last_print >= 0.5:
        last_print = now
        _print_status(hub)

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
    GPIO.cleanup()
    # カメラはモーターを止め終わってから片付ける（失敗しても停止処理には影響させない）
    if camera:
      try:
        camera.stop()
      except Exception as e:
        print("[camera] 停止時のエラー:", e)
    print("Exit")


if __name__ == "__main__":
  main()
