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
# 3. main.py を systemd のサービス（wheelchair.service）として登録し、crontab の自動起動をやめる。
#    admin がパスワードなしでこのサービスの start / stop / restart だけできるようにする
# 4. システムの記録（journal）を再起動しても残るようにする（突然の再起動の原因を追うため）
# 5. アクセスポイントの暗号を WPA2（CCMP）だけにする（TKIP の鍵の配り直しで10分ごとに切れていたため）
# 6. 電源を入れた直後から、モーター用のピンを停止状態（START/RUN/DIR=HIGH、PWM=LOW）にする
#    （main.py が動き出すまでの数十秒間、ピンが入力のままだとブレーキが外れるおそれがあるため）。
#    反映されるのは次にラズパイを起動したとき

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
if [ "$(nmcli -g ipv4.method con show "$CON" 2>/dev/null)" = "link-local" ]; then
  # 設定済みなら触らない（有線を張り直すと、有線経由の SSH が切れてこのスクリプトも止まるため）
  echo "[2] 有線LAN: 設定済み"
elif nmcli -t -f NAME con show | grep -qx "$CON"; then
  nmcli con mod "$CON" ipv4.method link-local ipv6.method link-local connection.autoconnect yes
  nmcli con up "$CON" >/dev/null 2>&1 || true
  echo "[2] 有線LAN: リンクローカルに設定しました"
else
  echo "[2] 有線LAN: 接続「$CON」が見つからないので変更しませんでした"
fi

# ---------- 3. main.py を systemd のサービスにする ----------
#   ここでは登録（起動時に立ち上がる設定）だけ行い、今は起動しない。
#   今動いている main.py を止めてサービスに切り替えるのは、人が確認してから行う
DIR=/home/admin/Desktop/Claude_WebControl
install -o root -g root -m 0644 "$DIR/wheelchair.service" /etc/systemd/system/wheelchair.service
chmod 0755 "$DIR/run.sh" "$DIR/safe_pins.sh"
systemctl daemon-reload
systemctl enable wheelchair.service >/dev/null 2>&1

# 二重起動を防ぐため、以前の自動起動（crontab の @reboot 行）を消す
if crontab -u admin -l 2>/dev/null | grep -q 'Claude_WebControl/run.sh'; then
  crontab -u admin -l | grep -v 'Claude_WebControl/run.sh' | crontab -u admin -
  echo "[3] crontab の自動起動行を削除しました（今動いている main.py はそのまま）"
fi

# admin がパスワードなしで、このサービスの起動・停止・再起動だけできるようにする
tmp=$(mktemp)
{
  for a in start stop restart; do
    echo "admin ALL=(root) NOPASSWD: /usr/bin/systemctl $a wheelchair, /usr/bin/systemctl $a wheelchair.service"
  done
} > "$tmp"
visudo -cf "$tmp" >/dev/null
install -o root -g root -m 0440 "$tmp" /etc/sudoers.d/wheelchair-service
rm -f "$tmp"
echo "[3] サービス: 登録しました（次の起動から systemd で立ち上がります）"

# ---------- 4. システムの記録（journal）を再起動で消さない ----------
#   突然の再起動（電源の瞬断など）があったとき、その前に何が起きていたかを追えるようにする。
#   SD カードを使いすぎないよう、最大 100MB に抑える
mkdir -p /etc/systemd/journald.conf.d /var/log/journal
cat > /etc/systemd/journald.conf.d/wheelchair.conf <<'EOF2'
[Journal]
Storage=persistent
SystemMaxUse=100M
EOF2
systemd-tmpfiles --create --prefix /var/log/journal >/dev/null 2>&1 || true
systemctl restart systemd-journald
echo "[4] システムの記録: 再起動しても残るようにしました（最大100MB）"

# ---------- 5. アクセスポイントの暗号を WPA2（AES/CCMP）だけにする ----------
#   未指定だと WPA/TKIP 混在になり、10分ごとのグループ鍵の配り直し（TKIP）に失敗して
#   アクセスポイントがタブレットを切断していた（タブレット側の記録は reason=2）。
#   切断のたびに車椅子が止まるので、CCMP のみにする
AP="WheelchairAP"
if [ "$(nmcli -g 802-11-wireless-security.proto,802-11-wireless-security.pairwise,802-11-wireless-security.group con show "$AP" 2>/dev/null | tr '\n' ' ')" = "rsn ccmp ccmp " ]; then
  echo "[5] Wi-Fi の暗号: 設定済み"
elif nmcli -t -f NAME con show | grep -qx "$AP"; then
  nmcli con mod "$AP" 802-11-wireless-security.proto rsn \
    802-11-wireless-security.pairwise ccmp 802-11-wireless-security.group ccmp
  # 張り直すとタブレットはいったん切れる（数秒でつなぎ直す）
  nmcli con up "$AP" >/dev/null 2>&1 || true
  echo "[5] Wi-Fi の暗号: WPA2（CCMP）のみにしました"
else
  echo "[5] Wi-Fi の暗号: 接続「$AP」が見つからないので変更しませんでした"
fi

# ---------- 6. 起動直後からモーター用のピンを停止状態にする ----------
#   ラズパイ4の GPIO17・18・20・21 などは、電源を入れた直後は「入力・プルダウン（LOW 寄り）」。
#   ドライバの入力は逆論理（LOW = ON）なので、main.py が動き出すまでの間に
#   ドライバが「運転・ブレーキ解除」と受け取るおそれがある。
#   起動の最初（Linux より前）にファームウェアが gpio= の行どおり出力にするので、
#   電源投入から1〜2秒で停止状態になる。番号は config.py・safe_pins.sh と合わせること
CFG=/boot/firmware/config.txt
MARK="# wheelchair: モーター用ピンを起動直後から停止状態に（setup_root.sh の 6）"
if grep -qF "$MARK" "$CFG"; then
  echo "[6] 起動直後のピン: 設定済み"
else
  cp -p "$CFG" "$CFG.bak_wheelchair_$(date +%Y%m%d%H%M%S)"
  {
    echo ""
    echo "[all]"
    echo "$MARK"
    echo "gpio=16,17,18,20,21,24=op,dh"
    echo "gpio=12,19=op,dl"
  } >> "$CFG"
  sync
  echo "[6] 起動直後のピン: 設定しました（次にラズパイを起動したときから有効）"
fi

echo "完了"
