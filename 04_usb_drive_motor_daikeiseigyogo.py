import os
from pathlib import Path

# lgpioの内部ファイルを作成できる場所に移動
os.chdir(Path.home())

# import sys, os
import RPi.GPIO as GPIO
import time
import numpy as np
import gamepad

# GPIOピンの定義
#1輪
PIN_STARTSTOP_1 = 18  # 白 RUN/BREAK
PIN_RUNBREAK_1  = 17  # 黒 START/STOP
PIN_DIR_1       = 24  # 灰 CW/CCW(回転方向)
PIN_PWM_1       = 12  # 緑 PWM制御
# PIN_SPD_1       = 5  # 赤 SPEED-OUT

#2輪
PIN_STARTSTOP_2 = 20  # 白 RUN/BREAK
PIN_RUNBREAK_2  = 21  # 黒 START/STOP
PIN_DIR_2       = 16  # 灰 CW/CCW(回転方向)
PIN_PWM_2       = 19  # 緑 PWM制御
# PIN_SPD_2       = 6   # 赤 SPEED-OUT

#車体定数
W = 10                # 車輪間距離
d = 10                # 車輪直径

w_right_out=0
w_left_out=0

# 逆論理定義
ON  = GPIO.LOW
OFF = GPIO.HIGH

# Gamepadライブラリの初期化
gp = gamepad.Gamepad()

# GPIO初期化
#1輪
GPIO.setmode(GPIO.BCM)
GPIO.setup(PIN_STARTSTOP_1, GPIO.OUT)
GPIO.setup(PIN_RUNBREAK_1,  GPIO.OUT)
GPIO.setup(PIN_DIR_1,       GPIO.OUT)
GPIO.setup(PIN_PWM_1,       GPIO.OUT)
# GPIO.setup(PIN_SPD_1,       GPIO.IN)
pwm1_1 = GPIO.PWM(PIN_PWM_1, 1000)  # PWMの設定 (PIN_PWMピン、100Hz)

# #2輪
# GPIO.setmode(GPIO.BCM)
GPIO.setup(PIN_STARTSTOP_2, GPIO.OUT)
GPIO.setup(PIN_RUNBREAK_2,  GPIO.OUT)
GPIO.setup(PIN_DIR_2,       GPIO.OUT)
GPIO.setup(PIN_PWM_2,       GPIO.OUT)
# GPIO.setup(PIN_SPD_2,       GPIO.IN)
pwm1_2 = GPIO.PWM(PIN_PWM_2, 1000)

# 回転数パラメータ
# [w_1, w_2] = [0, 0]

def setup():
  # 停止/LOW初期化
  #1輪（右）
  GPIO.output(PIN_STARTSTOP_1, OFF)
  GPIO.output(PIN_RUNBREAK_1,  OFF)
  GPIO.output(PIN_DIR_1,       OFF)
  pwm1_1.start(0)

  #2輪（左）
  GPIO.output(PIN_STARTSTOP_2, OFF)
  GPIO.output(PIN_RUNBREAK_2,  OFF)
  GPIO.output(PIN_DIR_2,       OFF)
  pwm1_2.start(0)

  time.sleep(.1)

def loop():
  # コントローラの値取得
  gpState = gp.update()
  x = gpState.left_stick.x
  y = gpState.left_stick.y

  # 行列計算
  input = np.array([1*y, -1*x]).T
  # a = np.array([[d/2,-d/2],[d/W,d/W]])
  # b = np.linalg.inv(a)
  b = np.array([[70, 30], [-70, 30]])
  [w_right,w_left]=np.dot(b, input).T # 角速度

  interval = 0.03
  high_duty = 100#上限設定
  mid_duty = 60#変化量設定
  low_duty = 20#下限設定
  vary_time = 3 / interval

  # 右輪
  global w_right_out
  if w_right == 0:
    GPIO.output(PIN_RUNBREAK_1, OFF)
  else:
    GPIO.output(PIN_STARTSTOP_1, ON)
    GPIO.output(PIN_RUNBREAK_1,  ON)
    GPIO.output(PIN_DIR_1,       OFF if w_right<0 else ON)
    # pwm1_1.ChangeDutyCycle(10*abs(w_right*d))
    #台形制御
    if w_right_out<w_right:
      w_right_out+=1
    if w_right_out>w_right:
          w_right_out-=1
    pwm1_1.ChangeDutyCycle(abs(w_right_out))#Duty比は0~100(10msだから1ずつ足せば1s後には最大いける)

  # 左輪
  global w_left_out
  if w_left == 0:
    GPIO.output(PIN_RUNBREAK_2, OFF)
  else:
    GPIO.output(PIN_STARTSTOP_2, ON)
    GPIO.output(PIN_RUNBREAK_2,  ON)
    GPIO.output(PIN_DIR_2,       OFF if w_left<0 else ON)
    # pwm1_2.ChangeDutyCycle(10*abs(w_left*d))
    #台形制御
    if w_left_out<w_left:
      w_left_out+=1
    if w_right_out>w_left:
      w_left_out-=1
    pwm1_2.ChangeDutyCycle(abs(w_left_out))#Duty比は0~100

  print("right:", w_right*d, type(w_right), "; left: ", w_left*d, type(w_left))

  # print("speed:", int(y*90))

  time.sleep(.01)   # delay 10 ms


if __name__ == "__main__":
  setup()
  try:
    while True:
      loop()

  except KeyboardInterrupt:
    print("Program interrupted by user")

  finally:
    # GPIO.cleanup() # ピン状態のリセット
    pass

  print("Exit")
