"""BLHD100K の SPEED 出力からモータの回転数を求めるクラス（元の encoder.py を修正したもの）

修正点
- RPi.GPIO の callback はピン番号を引数に渡すので interruptMethod(self, channel) に変更
- getSignedRPM が存在しない getOutputRPM を呼んでいたのを getRPM に修正

前提
- SPEED出力: モータ軸1回転あたり 30 パルス
- 減速比 50（GFS5G50）
- GPIO.setmode(GPIO.BCM) は呼び出し側で済ませておく
"""

import threading
import time
from collections import deque

import RPi.GPIO as GPIO


class ENCODER():
  def __init__(
    self,
    pinSpeed: int,
    ppr: float = 30.0,
    gearRatio: float = 50.0,
    pullUp: bool = True,
    avgSamples: int = 10,
    noPulseTimeout: float = 0.5,
  ):
    """
    :param int pinSpeed: GPIO番号（BCM）
    :param float ppr: 減速前の1回転あたりパルス数
    :param float gearRatio: 減速比
    :param bool pullUp: GPIOを内部プルアップするか
    :param int avgSamples: rpm計算に使う周期の平均サンプル数
    :param float noPulseTimeout: 最終パルスからこの秒数で停止とみなす
    """
    self.pinSpeed = pinSpeed
    self.ppr = float(ppr)
    self.gearRatio = float(gearRatio)
    self.noPulseTimeout = noPulseTimeout

    self.forward = True
    self.counter = 0
    self.absCounter = 0

    self.prevTimeNs = None
    self.periodNs = deque(maxlen=avgSamples)
    self.lastEdgeTime = None

    self._lock = threading.Lock()

    if pullUp:
      GPIO.setup(self.pinSpeed, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    else:
      GPIO.setup(self.pinSpeed, GPIO.IN)

    GPIO.add_event_detect(self.pinSpeed, GPIO.RISING, callback=self.interruptMethod)

  def interruptMethod(self, channel):
    """SPEED信号の立ち上がりエッジごとに呼ばれる"""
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
      self.lastEdgeTime = nowNs / 1e9

  def setForward(self, forward: bool):
    """SPEED出力だけでは回転方向が分からないので、指令方向を外から設定する"""
    with self._lock:
      self.forward = bool(forward)

  def _getSpeedFrequencyHz(self) -> float:
    with self._lock:
      if self.lastEdgeTime is None:
        return 0.0
      if time.monotonic() - self.lastEdgeTime > self.noPulseTimeout:
        # 止まった：次に動き出したときに古い周期を使わないよう消しておく
        self.periodNs.clear()
        self.prevTimeNs = None
        return 0.0
      if len(self.periodNs) == 0:
        return 0.0
      avgPeriodNs = sum(self.periodNs) / len(self.periodNs)
    if avgPeriodNs <= 0:
      return 0.0
    return 1_000_000_000.0 / avgPeriodNs

  def getMotorRPM(self) -> float:
    """モータ軸rpm（減速前）"""
    return self._getSpeedFrequencyHz() / self.ppr * 60.0

  def getRPM(self) -> float:
    """出力軸rpm（減速後）"""
    return self.getMotorRPM() / self.gearRatio

  def getSignedRPM(self) -> float:
    """指令方向に基づく符号付き出力軸rpm"""
    rpm = self.getRPM()
    with self._lock:
      forward = self.forward
    return rpm if forward else -rpm

  def getRevolution(self) -> float:
    """出力軸の累積回転数[rev]"""
    with self._lock:
      counter = self.counter
    return counter / (self.ppr * self.gearRatio)

  def resetCounter(self):
    with self._lock:
      self.counter = 0
      self.absCounter = 0

  def close(self):
    try:
      GPIO.remove_event_detect(self.pinSpeed)
    except RuntimeError:
      pass


if __name__ == "__main__":
  # 単体テスト：python3 encoder.py 5
  import sys
  GPIO.setmode(GPIO.BCM)
  enc = ENCODER(pinSpeed=int(sys.argv[1]) if len(sys.argv) > 1 else 5)
  try:
    while True:
      print(f"rpm = {enc.getRPM():.2f}")
      time.sleep(0.2)
  except KeyboardInterrupt:
    print("^C")
  finally:
    enc.close()
    GPIO.cleanup()
