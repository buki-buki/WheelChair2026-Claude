# 電動車椅子タブレット制御（創造性開発実習2）

## 構成
- Raspberry Pi 4B（Raspberry Pi OS / Debian 13）→ モータードライバ BLHD100K ×2（左右輪）
- タブレット（OPPO Pad SE）のChromeから操作。ラズパイがWebサーバー（ポート8000）
- ゲームパッドも予備として使用（モード切替は停止中のみ、長押し＋確定の2段階）

## ラズパイへの接続
- `ssh wheelchair`（admin@<IP>、ポート2222、鍵認証）
- 作業中はラズパイをノートPCのホットスポットに接続している
- 普段はラズパイがアクセスポイント（接続名 WheelchairAP、SSID Wheelchair-Pi、IP 192.168.4.1）
- アクセスポイントのままでも、LAN ケーブルでノートPCと直結すれば `ssh wheelchair-lan`（IPv6 リンクローカル）で入れる。ラズパイの有線はリンクローカル設定（setup_root.sh）
- ラズパイには時計用電池がない。時刻は接続したタブレットの時刻で自動で合わせる（timesync.py）。ノートPCから合わせるとき：`ssh wheelchair-lan "sudo -n /usr/local/sbin/wheelchair-settime $(date +%s)"`（Git Bash）

## プログラム
- ラズパイ上の場所：/home/admin/Desktop/Claude_WebControl（正本。USBメモリ版は使っていない）
- リポジトリ直下のファイルはラズパイ上の正本のコピー。ラズパイで変更したらここにも反映する
- 自動起動：ラズパイ起動時に crontab（`@reboot sleep 10 && .../run.sh`）で main.py が立ち上がる。出力は /home/admin/wheelchair.log（日時付き、状態が変わったときだけ）
- 手動起動：`python3 main.py`（仮想環境は使わない。python ではなく python3）。**先に自動起動分を止める**（`pkill -f main.py` → `pgrep -af main.py` で確認）。2つ動くと同じモーター端子を同時に操作して危険
- main.py が動いているかは `pgrep -af main.py`、ログは `tail -f /home/admin/wheelchair.log`
- 主なファイル：config.py（設定値）、motor.py、control.py、web_server.py、static/index.html、encoder.py、gamepad_input.py、camera.py（後方カメラ配信、ポート8001）

## 安全のルール（必ず守る）
- main.py の起動など、モーターが回る可能性がある操作は、実行前に必ず人間に確認する
- 走行テストは人間がその場で行う。Claudeは確認・修正・ログ調査まで
- ウォッチドッグ、停止ボタン、中立待ちなどの安全機能を弱める変更はしない

## 次の作業
- 後方カメラ表示（camera.py）とゲームパッドのイネーブル（LT＋RT）を実装済み。現地での走行テストが未実施