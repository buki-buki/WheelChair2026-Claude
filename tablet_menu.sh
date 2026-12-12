#!/bin/bash
# タブレット（Termux）から SSH で入ったときに、決まった操作だけをさせるメニュー
#
#   ラズパイの ~/.ssh/authorized_keys で、タブレットの鍵にこのスクリプトを強制する:
#     command="/home/admin/Desktop/Claude_WebControl/tablet_menu.sh",restrict,pty ssh-ed25519 AAAA... tablet
#   → タブレットの鍵では、シェルやほかのコマンドは使えない（ポート転送なども不可）
#
#   使い方（タブレットの Termux から）:
#     ssh wheelchair                 メニューを出す
#     ssh -t wheelchair status       状態を見る
#     ssh -t wheelchair log          ログの最後を見る（log follow で流し続ける。Ctrl+C で終わる）
#     ssh -t wheelchair restart      main.py を再起動（確認あり）
#     ssh -t wheelchair stop         main.py を止める（確認なし。止める操作は待たせない）
#     ssh -t wheelchair start        main.py を起動（確認あり）
#     ssh wheelchair time <UNIX秒>   ラズパイの時計をタブレットの時刻に合わせる
#
# 安全について
#   - 起動・再起動はモーターが回る可能性があるので、必ず確認を求める（端末がない場合は --yes が必要）
#   - 停止は確認なしですぐ行う
#   - 操作した内容は /home/admin/wheelchair.log と journal（wheelchair-tablet）に記録する

LOG=/home/admin/wheelchair.log
SERVICE=wheelchair

note() {
  # 操作の記録（ログファイルと journal の両方）
  echo "$(date '+%Y-%m-%d %H:%M:%S') [tablet] $*" >> "$LOG"
  logger -t wheelchair-tablet "$*"
}

confirm() {
  # $1: 質問文。--yes が付いていれば聞かない
  if [ "$YES" = 1 ]; then return 0; fi
  if [ ! -t 0 ]; then
    echo "確認が必要です。端末から実行するか、最後に --yes を付けてください"
    return 1
  fi
  printf '%s（y/N）: ' "$1"
  read -r ans
  [ "$ans" = "y" ] || [ "$ans" = "Y" ]
}

show_status() {
  local active pids since
  active=$(systemctl is-active "$SERVICE")
  pids=$(pgrep -f "python3 -u main.py" | tr '\n' ' ')
  since=$(systemctl show "$SERVICE" -p ActiveEnterTimestamp --value)
  echo "==== 車椅子プログラム ===="
  echo "サービス : $active${since:+（$since から）}"
  echo "main.py  : ${pids:-動いていません}"
  if [ "$(pgrep -fc 'python3 -u main.py')" -gt 1 ]; then
    echo "!!!! main.py が2つ以上動いています。止めてください !!!!"
  fi
  echo "時計     : $(date '+%Y-%m-%d %H:%M:%S')"
  echo "Wi-Fi    : 接続中の端末 $(/usr/sbin/iw dev wlan0 station dump 2>/dev/null | grep -c '^Station') 台"
  echo "---- 最新の状態（ログより）----"
  tr -d '\000' < "$LOG" | grep -v '\[camera\]\[ffmpeg\]' | tail -n 5
}

show_log() {
  if [ "$1" = "follow" ]; then
    echo "（Ctrl+C で終わります）"
    tail -n 20 -F "$LOG"
  else
    tr -d '\000' < "$LOG" | tail -n "${1:-30}"
  fi
}

do_stop() {
  note "停止を実行"
  sudo -n systemctl stop "$SERVICE" && echo "止めました" || echo "止められませんでした"
  show_status
}

do_start() {
  if [ "$(pgrep -fc 'python3 -u main.py')" -gt 0 ] && [ "$(systemctl is-active "$SERVICE")" != active ]; then
    echo "手動で起動した main.py が動いています。先にそちらを止めてください"
    return 1
  fi
  confirm "main.py を起動します。モーターが回る可能性があります。よいですか" || { echo "取り消しました"; return 1; }
  note "起動を実行"
  sudo -n systemctl start "$SERVICE" && sleep 3
  show_status
}

do_restart() {
  confirm "main.py を再起動します。モーターが回る可能性があります。よいですか" || { echo "取り消しました"; return 1; }
  note "再起動を実行"
  sudo -n systemctl restart "$SERVICE" && sleep 3
  show_status
}

do_time() {
  case "$1" in
    ''|*[!0-9]*) echo "使い方: time <UNIX時刻（秒）>"; return 1 ;;
  esac
  sudo -n /usr/local/sbin/wheelchair-settime "$1" && note "時計を合わせた"
}

menu() {
  # メニュー中の Ctrl+C ではメニューを終わらせない（ログを流しているときは tail だけが止まって戻る）
  trap ':' INT
  while true; do
    echo
    echo "==== 車椅子 操作メニュー ===="
    echo " 1) 状態を見る"
    echo " 2) ログを見る（最後の30行）"
    echo " 3) ログを流し続ける（Ctrl+C で戻る）"
    echo " 4) 再起動する"
    echo " 5) 止める"
    echo " 6) 起動する"
    echo " 0) 終わる"
    printf '番号: '
    read -r n || exit 0
    case "$n" in
      1) show_status ;;
      2) show_log ;;
      3) show_log follow ;;
      4) do_restart ;;
      5) do_stop ;;
      6) do_start ;;
      0|q) exit 0 ;;
      *) echo "番号を選んでください" ;;
    esac
  done
}

# ---- 入口 ----
# authorized_keys の command= から呼ばれると、タブレットが指定したコマンドは SSH_ORIGINAL_COMMAND に入る。
# 直接実行したとき（テスト）は引数を使う
if [ -n "${SSH_ORIGINAL_COMMAND+x}" ]; then
  # shellcheck disable=SC2086
  set -- $SSH_ORIGINAL_COMMAND
fi
YES=0
for a in "$@"; do [ "$a" = "--yes" ] && YES=1; done

case "${1:-menu}" in
  menu)    menu ;;
  status)  show_status ;;
  log)     show_log "$2" ;;
  stop)    do_stop ;;
  start)   do_start ;;
  restart) do_restart ;;
  time)    do_time "$2" ;;
  *)       echo "使えるコマンド: status / log [行数|follow] / stop / start / restart / time <秒>（何も付けなければメニュー）"; exit 2 ;;
esac
