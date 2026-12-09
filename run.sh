#!/bin/sh
# ラズパイ起動時に main.py を自動で立ち上げる（crontab の @reboot から呼ぶ）
#   crontab -e で次の1行を登録する:
#   @reboot sleep 10 && /home/admin/Desktop/Claude_WebControl/run.sh
#
# 出力は /home/admin/wheelchair.log に日時付きで追記する。
# 10MB を超えていたら起動時に wheelchair.log.1 に回す（1世代だけ残す）。

LOG=/home/admin/wheelchair.log
MAX_BYTES=10000000

cd "$(dirname "$0")" || exit 1

if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt "$MAX_BYTES" ]; then
  mv -f "$LOG" "$LOG.1"
fi

echo "$(date '+%Y-%m-%d %H:%M:%S') ===== run.sh: main.py を起動します =====" >> "$LOG"
# exec で置き換えるので、停止の信号（SIGTERM など）は main.py に直接届く
exec /usr/bin/python3 -u main.py >> "$LOG" 2>&1
