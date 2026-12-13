"""モータードライバ1台（車輪1つ）を扱うクラス

旧コードからの変更点
- 逆方向の指令が来たら、いったん停止 → REVERSE_DELAY 待つ → 逆方向に加速（高Dutyのまま反転しない）
- 停止時は Duty も 0 に戻す（再発進時に前回のDutyで急に走り出さない）
- 台形制御は経過時間ベース（ループ周期がぶれても加速度が一定）
- 目標値の前後で ±1 を行ったり来たりしない
"""

import math
import time

import RPi.GPIO as GPIO

import config

# ドライバ入力は逆論理
ON  = GPIO.LOW
OFF = GPIO.HIGH


class Wheel:
  def __init__(self, name: str, pin_startstop: int, pin_runbrake: int,
               pin_dir: int, pin_pwm: int, freq: float = config.PWM_FREQ_HZ):
    self.name = name
    self.pin_startstop = pin_startstop
    self.pin_runbrake = pin_runbrake
    self.pin_dir = pin_dir
    self.pin_pwm = pin_pwm

    for pin in (pin_startstop, pin_runbrake, pin_dir):
      GPIO.setup(pin, GPIO.OUT, initial=OFF)
    GPIO.setup(pin_pwm, GPIO.OUT)
    self._pwm = GPIO.PWM(pin_pwm, freq)
    self._pwm.start(0)

    self.duty = 0.0          # 現在の出力Duty（符号付き、-100〜100）
    self._last_sign = 0      # 最後に回っていた向き（+1 / -1 / 0）
    self._stopped_at = time.monotonic()

  @property
  def direction_sign(self) -> int:
    """今（または最後に）回っている向き。エンコーダの回転数に符号をつけるのに使う"""
    if self.duty > 0:
      return 1
    if self.duty < 0:
      return -1
    return self._last_sign

  # ------------------------------------------------
  def brake(self):
    """即停止（RUN/BRAKE を OFF、Duty 0）"""
    self._pwm.ChangeDutyCycle(0)
    GPIO.output(self.pin_runbrake, OFF)
    if self.duty != 0:
      self._last_sign = 1 if self.duty > 0 else -1
      self._stopped_at = time.monotonic()
    self.duty = 0.0

  def _start(self, sign: int):
    GPIO.output(self.pin_dir, ON if sign > 0 else OFF)
    GPIO.output(self.pin_startstop, ON)
    GPIO.output(self.pin_runbrake, ON)

  def _output(self):
    self._pwm.ChangeDutyCycle(abs(self.duty))

  # ------------------------------------------------
  def update(self, target: float, dt: float):
    """目標Duty（符号付き）に向けて1周期ぶん出力を更新する"""
    target = max(-100.0, min(100.0, float(target)))
    now = time.monotonic()

    reversing = (self.duty != 0 and target != 0
                 and (target > 0) != (self.duty > 0))

    # --- 停止 or 反転：まず止める ---
    if target == 0 or reversing:
      if self.duty == 0:
        return
      if config.STOP_MODE == "ramp":
        mag = abs(self.duty) - config.DECEL_DUTY_PER_SEC * dt
        if mag > 0:
          self.duty = math.copysign(mag, self.duty)
          self._output()
          return
      self.brake()
      return

    sign = 1 if target > 0 else -1

    # --- 停止状態からの発進 ---
    if self.duty == 0:
      # 直前と逆向きなら、止まってから REVERSE_DELAY 待つ
      if (self._last_sign != 0 and sign != self._last_sign
          and now - self._stopped_at < config.REVERSE_DELAY):
        return
      self._start(sign)

    # --- 台形制御 ---
    mag_now, mag_tgt = abs(self.duty), abs(target)
    if mag_tgt > mag_now:
      mag = min(mag_tgt, mag_now + config.ACCEL_DUTY_PER_SEC * dt)
    else:
      mag = max(mag_tgt, mag_now - config.DECEL_DUTY_PER_SEC * dt)
    self.duty = math.copysign(mag, target)
    self._last_sign = sign
    self._output()

  # ------------------------------------------------
  def close(self):
    """終了処理：止めてからPWMを止める

    ピンは出力のまま（START/STOP・RUN/BRAKE・CW/CCW = OFF、PWM = LOW）残す。
    GPIO.cleanup() で入力に戻すと、配線の状態しだいでドライバが ON と受け取るおそれがあるため
    """
    try:
      self.brake()
      GPIO.output(self.pin_startstop, OFF)
      GPIO.output(self.pin_dir, OFF)
      self._pwm.stop()
      GPIO.output(self.pin_pwm, GPIO.LOW)
    except Exception:
      pass
