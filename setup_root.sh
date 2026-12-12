#!/bin/sh
# 管理者権限が必要な設定を一度だけ行うスクリプト（何度実行しても同じ結果になる）
#   実行: sudo sh /home/admin/Desktop/Claude_WebControl/setup_root.sh
#
# 1. 時刻合わせ用コマンド /usr/local/sbin/wheelchair-settime を置き、
#    admin ユーザーがパスワードなしで「これだけ」実行できるようにする
#    （ラズパイには時計用電池がなく、アクセスポイント動作中はネットで時刻を合わせられないため、
#     接続してきたタブレットやノートPCの時刻を使う）
# 2. 有線LAN（有線接続 1）を、DHCP なしでも落ちない「リンクローカル」にする
#    （ノートPCと LAN ケーブルで直結して保守するため）

set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "sudo をつけて実行してください: sudo sh $0" >&2
  exit 1
fi

# ---------- 1. 時刻合わせ ----------
cat > /usr/local/sbin/wheelchair-settime <<'EOF'
#!/bin/sh
# 使い方: wheelchair-settime <UNIX時刻（秒）>
# 2026-01-01 〜 2100-01-01 の範囲の数字だけを受け付ける
set -eu
t="${1:-}"
case "$t" in
  ''|*[!0-9]*) echo "数字（UNIX時刻・秒）を指定してください" >&2; exit 2 ;;
esac
if [ "$t" -lt 1767225600 ] || [ "$t" -gt 4102444800 ]; then
  echo "範囲外の時刻です: $t" >&2
  exit 2
fi
date -s "@$t" >/dev/null
# 次の起動時にもこの時刻の近くから始まるように保存（fake-hwclock があれば）
if command -v fake-hwclock >/dev/null 2>&1; then
  fake-hwclock save >/dev/null 2>&1 || true
fi
date '+%Y-%m-%d %H:%M:%S'
EOF
chown root:root /usr/local/sbin/wheelchair-settime
chmod 0755 /usr/local/sbin/wheelchair-settime

tmp=$(mktemp)
echo "admin ALL=(root) NOPASSWD: /usr/local/sbin/wheelchair-settime" > "$tmp"
visudo -cf "$tmp" >/dev/null
install -o root -g root -m 0440 "$tmp" /etc/sudoers.d/wheelchair-settime
rm -f "$tmp"
echo "[1] 時刻合わせ: 設定しました"

# ---------- 2. 有線LAN ----------
CON="有線接続 1"
if nmcli -t -f NAME con show | grep -qx "$CON"; then
  nmcli con mod "$CON" ipv4.method link-local ipv6.method link-local connection.autoconnect yes
  nmcli con up "$CON" >/dev/null 2>&1 || true
  echo "[2] 有線LAN: リンクローカルに設定しました"
else
  echo "[2] 有線LAN: 接続「$CON」が見つからないので変更しませんでした"
fi

echo "完了"
