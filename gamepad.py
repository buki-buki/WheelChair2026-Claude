import pygame
from dataclasses import dataclass
from enum import IntEnum

# コントローラの入力規格をDirectInputに設定

class Button(IntEnum):
  """
  コントローラ本体の刻印番号 - 1
  """
  A = 0
  B = 1
  X = 2
  Y = 3

  LB = 4
  RB = 5
  LT = 6
  RT = 7

  L_STICK = 8
  R_STICK = 9

  BACK = 10
  START = 11
  HOME = 12


@dataclass
class Stick:
  x: int = 0
  y: int = 0


@dataclass
class Hat:
  x: int = 0
  y: int = 0


@dataclass
class GamepadState:
  left_stick: Stick
  right_stick: Stick
  hat: Hat
  buttons: dict[Button, bool]


class Gamepad:
  """
  ELECOM USBゲームパッド用入力クラス

  出力:
    stick.x:
      左  -1.0
      中央 0.0
      右  +1.0

    stick.y:
      下  -1.0
      中央 0.0
      上  +1.0

    hat:
      x: 左=-1, 中央=0, 右=+1
      y: 下=-1, 中央=0, 上=+1

    buttons:
      True / False
  """

  def __init__(
    self,
    joystick_id: int = 0,
    deadzone: float = 0.1,
  ):
    pygame.init()
    pygame.joystick.init()

    if pygame.joystick.get_count() == 0:
      raise RuntimeError("Gamepad is Inconnected")

    if joystick_id >= pygame.joystick.get_count():
      raise RuntimeError(
        f"joystick_id={joystick_id} is Invalid"
      )

    self.joystick = pygame.joystick.Joystick(joystick_id)
    self.joystick.init()

    self.deadzone = deadzone

    print(f"Gamepad connected: {self.joystick.get_name()}")
    print(f"Axes    : {self.joystick.get_numaxes()}")
    print(f"Buttons : {self.joystick.get_numbuttons()}")
    print(f"Hats    : {self.joystick.get_numhats()}")

  def _apply_deadzone(self, value: float) -> float:
    """
    デッドゾーンを適用し、
    デッドゾーン外を再び 0～1 にリスケールする。
    """
    if abs(value) < self.deadzone:
      return 0.0

    sign = 1.0 if value > 0 else -1.0

    value = (
      abs(value) - self.deadzone
    ) / (
      1.0 - self.deadzone
    )

    return sign * value

  def _read_axis(self, axis: int) -> float:
    value = self.joystick.get_axis(axis)
    return self._apply_deadzone(value)

  def get_left_stick(self) -> Stick:
      # ELECOMコントローラで
      # LX=0, LY=1 と確認済みと仮定
      x = self._read_axis(0)

      # pygameでは通常
      # 上 = -1
      # 下 = +1
      # なので符号反転
      y = - self._read_axis(1)

      return Stick(x=x, y=y)

  def get_right_stick(self) -> Stick:
      # RX=2, RY=3 と確認済みと仮定
      x = self._read_axis(2)
      y = - self._read_axis(3)

      return Stick(x=x, y=y)

  def get_hat(self) -> Hat:
      if self.joystick.get_numhats() == 0:
          return Hat()

      x, y = self.joystick.get_hat(0)

      return Hat(x=x, y=y)

  def get_button(self, button: Button) -> bool:
      index = int(button)

      if index >= self.joystick.get_numbuttons():
          return False

      return bool(
          self.joystick.get_button(index)
      )

  def get_buttons(self) -> dict[Button, bool]:
      return {
          button: self.get_button(button)
          for button in Button
      }

  def update(self) -> GamepadState:
      """
      pygameのイベントを更新し、
      現在のコントローラ状態を取得する。
      """

      # pygame内部の入力状態を更新
      pygame.event.pump()

      return GamepadState(
          left_stick=self.get_left_stick(),
          right_stick=self.get_right_stick(),
          hat=self.get_hat(),
          buttons=self.get_buttons(),
      )

  def close(self):
      self.joystick.quit()
      pygame.joystick.quit()
      pygame.quit()


# ====================
# 以下デバッグ用
# ====================
if __name__ == "__main__":
  import time
  gamepad = Gamepad()

  try:
    sleep_time = .1
    while True:
      print(gamepad.update())
      time.sleep(sleep_time)
  except KeyboardInterrupt:
    print("^C")
  finally:
    gamepad.close()
