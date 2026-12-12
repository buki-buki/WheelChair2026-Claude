#!/bin/sh
# タブレット（Termux）の公開鍵を、「操作メニューだけ使える鍵」として登録する
#   使い方: sh add_tablet_key.sh <公開鍵ファイル（tablet.pub）>
#
# authorized_keys に次の形で1行足す（同じ鍵がすでにあれば何もしない）:
#   command="…/tablet_menu.sh",restrict,pty ssh-ed25519 AAAA... コメント
#   - command= : この鍵で入ると、何をしようとしても tablet_menu.sh だけが動く
#   - restrict : ポート転送・エージェント転送・X11 転送などを全部禁止
#   - pty      : メニューの入力と「ログを流し続ける」のために端末だけは許す

set -eu
KEYFILE="${1:-}"
MENU=/home/admin/Desktop/Claude_WebControl/tablet_menu.sh
AUTH=/home/admin/.ssh/authorized_keys

if [ -z "$KEYFILE" ] || [ ! -f "$KEYFILE" ]; then
  echo "使い方: sh $0 <公開鍵ファイル>" >&2
  exit 2
fi

key=$(tr -d '\r' < "$KEYFILE" | head -n 1)
case "$key" in
  ssh-ed25519\ *|ssh-rsa\ *|ecdsa-sha2-*) ;;
  *) echo "公開鍵の形式ではありません（ssh-ed25519 ... で始まるファイルを指定してください）" >&2; exit 2 ;;
esac
# 公開鍵として読めるか確かめる（秘密鍵や壊れたファイルを登録しない）
printf '%s\n' "$key" | ssh-keygen -l -f - >/dev/null 2>&1 || { echo "公開鍵として読めません" >&2; exit 2; }

body=$(printf '%s' "$key" | awk '{print $2}')
if grep -qF "$body" "$AUTH" 2>/dev/null; then
  echo "この鍵はすでに登録されています"
  exit 0
fi

cp "$AUTH" "$AUTH.bak_$(date +%Y%m%d%H%M%S)"
printf 'command="%s",restrict,pty %s\n' "$MENU" "$key" >> "$AUTH"
chmod 600 "$AUTH"
echo "登録しました: $(printf '%s\n' "$key" | ssh-keygen -l -f -)"
