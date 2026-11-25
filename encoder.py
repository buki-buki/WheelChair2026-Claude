import time
import threading
from collections import deque

import RPi.GPIO as GPIO


class ENCODER():
  """
  Oriental Motor BLHD100K の SPEED 出力を RPi.GPIO で読むクラス。

  - SPEED出力: モータ軸1回転あたり30 pulse想定
  - GFS5G50: 減速比50
  - GPIO番号はBCM番号で指定
  - RPi.GPIOのcallbackでバックグラウンド的にエッジ検出する
  """

  def __init__(
    self,
    pinSpeed: int,
    ppr: float = 30.0,
    gearRatio: float = 50.0,
    pullUp: bool = True,
    avgSamples: int = 10,
    noPulseTimeout: float = 0.5,
  ):
    """BLHD100KのSPEED出力を取得してRPMなどに変換するclass

    :param int pinSpeed: GPIO番号（BCM）
    :param float ppr: 減速前のppr
    :param float gearRatio: ギヤ比
    :param bool pullUp: GPIOを内部プルアップするか
    :param int avgSamples: rpm計算の周期サンプル数
    :param float noPulseTimeout: 最終パルスから停止判定をするまでの秒数
    """

    self.pinSpeed = pinSpeed
    self.ppr = float(ppr)
    self.gearRatio = float(gearRatio)
    self.pullUp = pullUp
    self.avgSamples = avgSamples
    self.noPulseTimeout = noPulseTimeout

    # 正転初期化
    self.forward = True

    # カウント値
    self.counter = 0
    self.absCounter = 0

    # 周期計測変数
    self.prevTimeNs = None
    self.periodNs = deque(maxlen=avgSamples)
    self.lastEdgeTime = None

    # callbackとメインループを並列で処理するようにする
    self._lock = threading.Lock()

    # GPIOの設定
    # GPIO.setmode(GPIO.BCM)
    if self.pullUp:
      GPIO.setup(self.pinSpeed, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    else:
      GPIO.setup(self.pinSpeed, GPIO.IN)

    # エッジ検出の設定
    GPIO.add_event_detect(
      self.pinSpeed,
      GPIO.RISING,
      callback=self.interruptMethod
    )

  def interruptMethod(self):
    """
    RPi.GPIOのcallback関数。
    SPEED信号の立ち上がりエッジごとに呼ばれる。
    """

    now = time.monotonic()
    nowNs = time.monotonic_ns()

    with self._lock:
      if self.forward:
        self.counter += 1
      else:
        self.counter -= 1

      self.absCounter += 1

      if self.prevTimeNs is not None:
        dtNs = nowNs - self.prevTimeNs

        if dtNs > 0:
          self.periodNs.append(dtNs)

      self.prevTimeNs = nowNs
      self.lastEdgeTime = now

  def setForward(self, forward: bool):
    # SPEED出力単体では回転方向が分からない
    """モータ指令方向に合わせて外部から回転方向を設定する。

    :param forward: True:CW False:CCW
    """

    with self._lock:
      self.forward = bool(forward)

  def _getSpeedFrequencyHz(self) -> float:
    """
    SPEED出力の周波数[Hz]を返す。
    直近のパルス周期を平均して計算する。
    """

    with self._lock:
      if self.lastEdgeTime is None:
        return 0.0

      if time.monotonic() - self.lastEdgeTime > self.noPulseTimeout:
        return 0.0

      if len(self.periodNs) == 0:
        return 0.0

      avgPeriodNs = sum(self.periodNs) / len(self.periodNs)

    if avgPeriodNs <= 0:
      return 0.0

    return 1_000_000_000.0 / avgPeriodNs

  def getMotorRPM(self) -> float:
    """モータ軸rpmを返す。

    :return float: 減速器減速前のRPM
    """

    freqHz = self._getSpeedFrequencyHz()
    rpm = freqHz / self.ppr * 60.0
    return float(rpm)

  def getRPM(self) -> float:
    """出力rpmを返す。

    :return float: 減速後の出力RPM
    """

    return float(self.getMotorRPM() / self.gearRatio)

  def getSignedRPM(self) -> float:
    """指令方向に基づく符号付き出力軸rpmを返す。

    :return float: 減速後の符号付出力RPM
    """

    rpm = self.getOutputRPM()

    with self._lock:
      forward = self.forward

    return float(rpm if forward else -rpm)

  def getMotorRevolution(self) -> float:
    """モータ軸の累積回転数[rev]を返す。

    :return float: 減速前の累積回転数
    """

    with self._lock:
      counter = self.counter

    return float(counter / self.ppr)

  def getRevolution(self) -> float:
    """出力軸の累積回転数[rev]を返す。

    :return float: 減速後の累積回転数
    """

    with self._lock:
      counter = self.counter

    return float(counter / (self.ppr * self.gearRatio))

  def getDegrees(self) -> float:
    """出力軸の累積角度[deg]を返す。

    :return float: 減速後の累積角度
    """

    return float(360.0 * self.getRevolution())

  def resetCounter(self):
    "累積回転数のリセット"
    with self._lock:
      self.counter = 0
      self.absCounter = 0

  def close(self):
    try:
      GPIO.remove_event_detect(self.pinSpeed)
    except RuntimeError:
      pass


# --------------------------------------------------
# サンプル

if __name__ == "__main__":
  GPIO.setmode(GPIO.BCM)
  enc = ENCODER(pinSpeed=13)
  try:
    while True:
      rpm = enc.getRPM()
      print(f"rpm = {rpm:.2f}")

      time.sleep(0.02)
  
  except KeyboardInterrupt:
    print("^C")
  finally:
    enc.close()
    GPIO.cleanup()
