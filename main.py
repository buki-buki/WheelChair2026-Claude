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


def _raise_interrupt(signum, frame):
  raise KeyboardInterrupt


def _print_status(hub: ControlHub):
  s = hub.get_status()
  line = (f"[{MODE_NAME[Mode(s['mode'])]}] 速度 {s['speed_percent']:+6.1f}% "
          f"(右 {s['duty_right']:+6.1f} / 左 {s['duty_left']:+6.1f}) "
          f"pad:{'○' if s['gamepad_connected'] else '×'} "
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

  hub = ControlHub()
  loop = ControlLoop(hub, right, left)
  gamepad_in = GamepadInput(hub)

  loop.start()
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
    right.close()
    left.close()
    gamepad_in.close()
    GPIO.cleanup()
    print("Exit")


if __name__ == "__main__":
  main()
