"""ゲームパッドを入力元として ControlHub に指令を送る

- ゲームパッドが無くても起動できる（2秒ごとに接続を再試行）
- 途中で抜けたら指令が止まる → ControlHub のウォッチドッグで停止
- イネーブル：LT（刻印7）と RT（刻印8）を両手で同時に押している間だけ走行できる。
  どちらかを離すと即停止し、押し直してもスティックを中立に戻すまで動かない
- モード切替：START を長押し（GAMEPAD_SWITCH_HOLD_SEC 秒）→ A で確定
"""

import time

import pygame

import config
from control import ControlHub, Mode
from gamepad import Button, Gamepad


class GamepadInput:
  def __init__(self, hub: ControlHub):
    self.hub = hub
    self.gp = None
    self._retry_at = 0.0
    self._hold_start = None
    self._hold_fired = False
    self._prev_a = False
    self._prev_enabled = False

  def _connect(self):
    try:
      self.gp = Gamepad()
    except RuntimeError:
      self.gp = None
      try:
        pygame.joystick.quit()  # 次回の再試行で接続し直すため
      except Exception:
        pass

  def _disconnect(self):
    print("[gamepad] 切断されました")
    self.gp = None
    self._prev_enabled = False
    try:
      pygame.joystick.quit()
    except Exception:
      pass

  def poll(self):
    """メインループから一定周期で呼ぶ"""
    now = time.monotonic()

    if self.gp is None:
      if now >= self._retry_at:
        self._retry_at = now + 2.0
        self._connect()
      return

    try:
      if pygame.event.get(pygame.JOYDEVICEREMOVED):
        self._disconnect()
        return
      state = self.gp.update()
    except pygame.error:
      self._disconnect()
      return

    enabled = state.buttons[Button.LT] and state.buttons[Button.RT]
    if enabled != self._prev_enabled:
      print(f"[gamepad] イネーブル {'ON' if enabled else 'OFF'}")
      self._prev_enabled = enabled
    self.hub.update_command(Mode.GAMEPAD, state.left_stick.x, state.left_stick.y, enabled)
    self._handle_mode_buttons(state.buttons, now)

  def _handle_mode_buttons(self, buttons, now: float):
    # 1段階目：START 長押し
    if buttons[Button.START]:
      if self._hold_start is None:
        self._hold_start = now
        self._hold_fired = False
      elif not self._hold_fired and now - self._hold_start >= config.GAMEPAD_SWITCH_HOLD_SEC:
        self._hold_fired = True
        ok, msg = self.hub.request_mode_change(Mode.GAMEPAD, Mode.GAMEPAD)
        print(f"[gamepad] {msg}" + ("（A で確定）" if ok else ""))
    else:
      self._hold_start = None

    # 2段階目：A で確定（押した瞬間だけ）
    a = buttons[Button.A]
    if a and not self._prev_a and self.hub.has_pending(Mode.GAMEPAD):
      ok, msg = self.hub.confirm_mode_change(Mode.GAMEPAD)
      print(f"[gamepad] {msg}")
    self._prev_a = a

  def close(self):
    if self.gp is not None:
      try:
        self.gp.close()
      except Exception:
        pass
