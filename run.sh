#!/bin/sh
# main.py をログファイルに書き出しながら起動する
#   ラズパイ起動時は systemd のサービス（wheelchair.service）から呼ばれる。
#   起動・停止は sudo systemctl start / stop / restart wheelchair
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
