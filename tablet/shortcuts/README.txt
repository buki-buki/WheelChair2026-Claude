タブレット（OPPO Pad SE）の Termux:Widget 用ボタン

置き場所：Termux の ~/.shortcuts/（実行権限をつける）
  mkdir -p ~/.shortcuts && cp /sdcard/Download/shortcuts/[1-5]_* ~/.shortcuts/ && chmod 700 ~/.shortcuts/*

前提
- Termux と Termux:Widget を F-Droid から入れる（同じ配布元のものをそろえる）
- ~/.ssh/config に Host wheelchair（192.168.4.1、ポート 2222、ユーザー admin）
- タブレットの鍵をラズパイに登録済み（add_tablet_key.sh）。この鍵では tablet_menu.sh しか動かない

ボタン
  1_状態     状態を見る
  2_ログ     ログを流し続ける（Ctrl+C で終わる）
  3_停止     main.py を止める（確認なし）
  4_再起動   main.py を再起動（確認あり）
  5_メニュー 操作メニューを開く（起動もここから）
