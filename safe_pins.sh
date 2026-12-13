#!/bin/sh
# モーター用のピンを「止まっている状態」の出力にする
#   ドライバの入力は逆論理（LOW = ON）なので、
#     START/STOP・RUN/BRAKE・CW/CCW → HIGH（OFF：停止・ブレーキ）
#     速度指令PWM                    → LOW（Duty 0：速度 0）
#   を出し続ける。ピンを「入力」のままにすると、配線の状態しだいで
#   ドライバが ON（ブレーキ解除）と受け取るおそれがあるため。
#
# 呼ばれる場面
#   - wheelchair.service の ExecStopPost：main.py が止まった直後に必ず実行される
#     （正常終了・systemctl stop・異常終了・kill -9 のどれでも）
#   - 手で実行してもよい（管理者権限は不要。admin は gpio グループ）
#
# 起動直後（main.py が動く前）は /boot/firmware/config.txt の gpio= 行が同じ状態にする
# （setup_root.sh の 6）。ピン番号を変えたら config.py・config.txt と合わせること

# config.py の PIN_STARTSTOP_* / PIN_RUNBRAKE_* / PIN_DIR_*（右 18,17,24 / 左 20,21,16）
OFF_HIGH="16,17,18,20,21,24"
# config.py の PIN_PWM_*（右 12 / 左 19）
PWM_LOW="12,19"

LOG=/home/admin/wheelchair.log

if /usr/bin/pinctrl set "$OFF_HIGH" op dh && /usr/bin/pinctrl set "$PWM_LOW" op dl; then
  msg="モーター用のピンを停止状態（START/RUN/DIR=HIGH、PWM=LOW）にしました"
  rc=0
else
  msg="モーター用のピンを停止状態にできませんでした"
  rc=1
fi
echo "$(date '+%Y-%m-%d %H:%M:%S') [safe_pins] $msg${SERVICE_RESULT:+（終了の理由: $SERVICE_RESULT / $EXIT_CODE $EXIT_STATUS）}" >> "$LOG" 2>/dev/null
exit $rc
