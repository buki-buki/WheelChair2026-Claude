"""入力元（ゲームパッド・タブレット）と制御ループをつなぐ部分

- ControlHub  : 各入力元からの指令・現在のモード・状態を保持する（スレッド間の共有データ）
- ControlLoop : 一定周期で ControlHub から目標を読み、車輪に出力するスレッド

入力元は ControlHub.update_command() を呼ぶだけで、モーターには触らない。
安全のための判断（ウォッチドッグ、中立待ち、モード切替）はすべて ControlHub に集める。
"""

import math
import threading
import time
from enum import Enum

import config


class Mode(str, Enum):
  GAMEPAD = "gamepad"
  TABLET = "tablet"


MODE_NAME = {Mode.GAMEPAD: "ゲームパッド", Mode.TABLET: "タブレット"}


def mix(x: float, y: float) -> tuple[float, float]:
  """スティック (x, y) → 右・左の目標Duty（旧コードの行列計算と同じ）"""
  right = config.FORWARD_GAIN * y - config.TURN_GAIN * x
  left = -config.FORWARD_GAIN * y - config.TURN_GAIN * x
  return right * config.SPEED_LIMIT, left * config.SPEED_LIMIT


def _clamp(v: float) -> float:
  return max(-1.0, min(1.0, float(v)))


class ControlHub:
  def __init__(self):
    self._lock = threading.Lock()
    self.mode = Mode(config.DEFAULT_MODE)

    # 入力元ごとの最新指令 (x, y, 受信時刻, イネーブル)
    #   イネーブル：ゲームパッドは LT＋RT を両方押している間だけ True。タブレットは常に True
    self._cmd = {m: (0.0, 0.0, 0.0, False) for m in Mode}

    # 起動直後・モード切替直後・通信途絶後は、スティックが中立に戻るまで動かさない
    self._need_neutral = True
    self._stop_reason = "起動直後：スティックを中立にしてください"

    # モード切替の要求 (要求元, 切替先, 要求時刻)
    self._pending = None

    self._duty = (0.0, 0.0)  # 実際の出力（右, 左）
    self._speed = None       # エンコーダから求めた車速 [km/h]（前進が正）。エンコーダなしは None
    self.fault = None

  # ================================================
  # 入力元から呼ぶもの
  # ================================================
  def update_command(self, source: Mode, x: float, y: float, enabled: bool = True):
    """enabled=False の間は止める（イネーブルスイッチ）。押し直したあとも中立に戻すまで動かさない"""
    with self._lock:
      self._cmd[source] = (_clamp(x), _clamp(y), time.monotonic(), bool(enabled))

  def request_mode_change(self, source: Mode, target: Mode) -> tuple[bool, str]:
    """切替の1段階目（長押し完了時に呼ぶ）"""
    target = Mode(target)
    with self._lock:
      now = time.monotonic()
      if target == self.mode:
        return False, f"すでに{MODE_NAME[target]}モードです"
      if not self._is_stopped_locked(now):
        return False, "停止中のみ切り替えできます"

      if source == Mode.GAMEPAD:
        # ゲームパッドからは「ゲームパッドへの切替」だけ。乗っている人のタブレットが
        # つながっている間は割り込めない（タブレットが使えないときの予備）
        if target != Mode.GAMEPAD:
          return False, "タブレットへの切替はタブレットから行ってください"
        if self._connected_locked(Mode.TABLET, now):
          return False, "タブレット接続中は、タブレット側から切り替えてください"
      if target == Mode.TABLET and not self._connected_locked(Mode.TABLET, now):
        return False, "タブレットが接続されていません"

      self._pending = (source, target, now)
      return True, (f"{MODE_NAME[target]}への切替を受け付けました。"
                    f"{config.MODE_CONFIRM_WINDOW:.0f}秒以内に確定してください")

  def confirm_mode_change(self, source: Mode) -> tuple[bool, str]:
    """切替の2段階目（確定操作で呼ぶ）"""
    with self._lock:
      now = time.monotonic()
      self._expire_pending_locked(now)
      if self._pending is None:
        return False, "切替要求がありません（時間切れの可能性）"
      req_source, target, _ = self._pending
      if req_source != source:
        return False, "要求した側で確定してください"
      if not self._is_stopped_locked(now):
        self._pending = None
        return False, "動いているため切替を取り消しました"

      self.mode = target
      self._pending = None
      self._need_neutral = True
      self._stop_reason = f"{MODE_NAME[target]}モードに切り替えました：スティックを中立にしてください"
      return True, f"{MODE_NAME[target]}モードに切り替えました"

  def cancel_mode_change(self, source: Mode):
    with self._lock:
      if self._pending is not None and self._pending[0] == source:
        self._pending = None

  def emergency_stop(self, reason: str):
    """停止ボタン：どのモードでも止める。再び動かすにはスティックを中立に戻す必要がある"""
    with self._lock:
      self._need_neutral = True
      self._pending = None
      self._stop_reason = reason

  def require_neutral(self, source: Mode, reason: str):
    """source が操作中なら、中立に戻るまで動かさない（操作端末の切替時など）"""
    with self._lock:
      if self.mode == source:
        self._need_neutral = True
        self._stop_reason = reason

  def has_pending(self, source: Mode) -> bool:
    with self._lock:
      self._expire_pending_locked(time.monotonic())
      return self._pending is not None and self._pending[0] == source

  # ================================================
  # 制御ループから呼ぶもの
  # ================================================
  def get_target(self) -> tuple[float, float]:
    with self._lock:
      now = time.monotonic()
      self._expire_pending_locked(now)
      x, y, t, enabled = self._cmd[self.mode]

      # ウォッチドッグ：操作中の入力元から指令が途絶えたら停止
      if now - t > config.COMMAND_TIMEOUT:
        if not self._need_neutral:
          self._stop_reason = f"{MODE_NAME[self.mode]}からの通信が途絶えたため停止"
        elif t == 0.0:
          self._stop_reason = f"{MODE_NAME[self.mode]}が接続されていません"
        self._need_neutral = True
        return 0.0, 0.0

      # イネーブル：離されたら即停止。押し直しても、スティックを中立に戻すまで動かさない
      # （中立の確認はイネーブルを押している間だけ行う）
      if not enabled:
        if not self._need_neutral:
          self._stop_reason = "イネーブル（LT＋RT）が離されたため停止"
        elif self._stop_reason is None:
          self._stop_reason = "LT＋RT を押しながら操作してください"
        self._need_neutral = True
        return 0.0, 0.0

      neutral = abs(x) < config.NEUTRAL_THRESHOLD and abs(y) < config.NEUTRAL_THRESHOLD
      if self._need_neutral:
        if neutral:
          self._need_neutral = False
          self._stop_reason = None
        return 0.0, 0.0

      # 切替手続き中は動かさない
      if self._pending is not None:
        return 0.0, 0.0

      if neutral:
        return 0.0, 0.0
      return mix(x, y)

  def report_output(self, right: float, left: float, speed_kmh=None):
    with self._lock:
      self._duty = (right, left)
      self._speed = speed_kmh

  def set_fault(self, msg: str):
    with self._lock:
      self.fault = msg

  # ================================================
  # 状態表示（タブレットUI・コンソール用）
  # ================================================
  def get_status(self) -> dict:
    with self._lock:
      now = time.monotonic()
      self._expire_pending_locked(now)
      r, l = self._duty
      pending = None
      if self._pending is not None:
        src, tgt, t = self._pending
        pending = {"from": src.value, "to": tgt.value,
                   "remaining": round(config.MODE_CONFIRM_WINDOW - (now - t), 1)}
      return {
        "mode": self.mode.value,
        "pending": pending,
        "stop_reason": self._stop_reason,
        "duty_right": round(r, 1),
        "duty_left": round(l, 1),
        # 前進方向の速度（Duty %）。左は取り付けが逆向きなので符号を反転して平均
        "speed_percent": round((r - l) / 2, 1),
        "speed_kmh": None if self._speed is None else round(self._speed, 2),
        "tablet_connected": self._connected_locked(Mode.TABLET, now),
        "gamepad_connected": self._connected_locked(Mode.GAMEPAD, now),
        "gamepad_enabled": self._connected_locked(Mode.GAMEPAD, now) and self._cmd[Mode.GAMEPAD][3],
        "fault": self.fault,
      }

  # ================================================
  # 内部用（ロック取得済みで呼ぶ）
  # ================================================
  def _connected_locked(self, source: Mode, now: float) -> bool:
    return now - self._cmd[source][2] < config.TABLET_LOST_TIMEOUT

  def _is_stopped_locked(self, now: float) -> bool:
    r, l = self._duty
    if r != 0 or l != 0:
      return False
    x, y, t, _ = self._cmd[self.mode]
    if now - t > config.COMMAND_TIMEOUT:
      return True
    return abs(x) < config.NEUTRAL_THRESHOLD and abs(y) < config.NEUTRAL_THRESHOLD

  def _expire_pending_locked(self, now: float):
    if self._pending is not None and now - self._pending[2] > config.MODE_CONFIRM_WINDOW:
      self._pending = None


class ControlLoop(threading.Thread):
  """一定周期で目標を読み、台形制御して出力するスレッド"""

  def __init__(self, hub: ControlHub, right, left, encoders=None):
    """encoders: (右, 左) の ENCODER。None ならエンコーダなし"""
    super().__init__(name="ControlLoop", daemon=True)
    self.hub = hub
    self.right = right
    self.left = left
    self.encoders = encoders
    self._stop_event = threading.Event()

  def run(self):
    period = config.CONTROL_PERIOD
    prev = time.monotonic()
    next_time = prev
    try:
      while not self._stop_event.is_set():
        now = time.monotonic()
        dt = min(now - prev, 0.1)  # 処理が詰まっても一気に加速しない
        prev = now

        r, l = self.hub.get_target()
        self.right.update(r, dt)
        self.left.update(l, dt)
        self.hub.report_output(self.right.duty, self.left.duty, self._speed_kmh())

        next_time += period
        sleep = next_time - time.monotonic()
        if sleep > 0:
          time.sleep(sleep)
        else:
          next_time = time.monotonic()
    except Exception as e:
      self.hub.set_fault(repr(e))
      raise
    finally:
      # どんな終わり方でも必ず止める
      self.right.brake()
      self.left.brake()

  def _speed_kmh(self):
    if self.encoders is None:
      return None
    enc_r, enc_l = self.encoders
    # 右は正転が前進、左は取り付けが逆なので逆転が前進
    rpm_r = enc_r.getRPM() * self.right.direction_sign
    rpm_l = -enc_l.getRPM() * self.left.direction_sign
    rpm = (rpm_r + rpm_l) / 2
    return rpm * math.pi * config.WHEEL_DIAMETER_M * 60 / 1000

  def stop(self):
    self._stop_event.set()
