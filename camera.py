"""後方カメラの映像配信（MJPEG）

- カメラが出す MJPEG を ffmpeg でそのまま取り出し（再エンコードなし）、
  タブレットへ GET http://<ラズパイのIP>:8001/stream.mjpg で配信する
- 制御用の Web サーバー（8000番）とはポートもスレッドも分けてある。
  カメラが抜けた・ffmpeg が落ちた・通信が詰まった、などが起きても走行制御には影響しない
- 見ている端末がいないときは ffmpeg を止める（CPU と Wi-Fi を使わない）
- 端末ごとに「最新の1フレーム」だけを送るので、通信が遅い端末でも遅延が溜まらない

単体テスト（モーターは動かない）: python3 camera.py
"""

import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config

_BOUNDARY = "frame"
_FRAME_TIMEOUT = 5.0     # この秒数フレームが来なければ ffmpeg を止めて再起動する
_RETRY_DELAY = 3.0       # ffmpeg が終了してから再起動するまでの秒数
_IDLE_STOP = 3.0         # 見ている端末がいなくなってから ffmpeg を止めるまでの秒数
_MAX_FRAME_BYTES = 2 * 1024 * 1024


class Camera:
  def __init__(self):
    self._cond = threading.Condition()
    self._frame = None        # 最新の JPEG（bytes）
    self._seq = 0             # フレーム番号
    self._last_frame_at = 0.0
    self._clients = 0
    self._last_client_at = 0.0
    self._proc = None
    self._stop = threading.Event()
    self._server = None
    self._missing = False     # カメラが見つからないことを表示済み
    self._quiet = False       # 映像が取れない状態が続いていて、エラーの表示を止めている

  # ---- 起動・停止 ----
  def start(self):
    handler = type("CameraHandler", (_Handler,), {"camera": self})
    self._server = ThreadingHTTPServer((config.WEB_HOST, config.CAMERA_PORT), handler)
    self._server.daemon_threads = True
    threading.Thread(target=self._server.serve_forever, name="CameraHTTP", daemon=True).start()
    threading.Thread(target=self._capture_loop, name="CameraCapture", daemon=True).start()
    threading.Thread(target=self._stall_watch, name="CameraWatch", daemon=True).start()
    print(f"[camera] http://<ラズパイのIP>:{config.CAMERA_PORT}/stream.mjpg で待ち受け中"
          f"（{config.CAMERA_DEVICE} {config.CAMERA_SIZE} {config.CAMERA_FPS}fps）")

  def stop(self):
    self._stop.set()
    with self._cond:
      self._cond.notify_all()
    self._kill_proc()
    if self._server is not None:
      self._server.shutdown()
      self._server.server_close()

  # ---- 端末の出入り ----
  def add_client(self) -> bool:
    with self._cond:
      if self._clients >= config.CAMERA_MAX_CLIENTS:
        return False
      self._clients += 1
      self._last_client_at = time.monotonic()
      self._cond.notify_all()   # 止まっている取り込みを起こす
      return True

  def remove_client(self):
    with self._cond:
      self._clients -= 1
      self._last_client_at = time.monotonic()

  def wait_frame(self, last_seq: int, timeout: float):
    """last_seq より新しいフレームを待つ。来なければ (None, last_seq)"""
    with self._cond:
      # 取り込み再開直後は _frame が None なので、実際にフレームが届くまで待つ
      self._cond.wait_for(
        lambda: (self._frame is not None and self._seq != last_seq) or self._stop.is_set(), timeout)
      if self._seq == last_seq or self._frame is None:
        return None, last_seq
      return self._frame, self._seq

  # ---- 取り込み ----
  def _wanted(self) -> bool:
    with self._cond:
      return self._clients > 0 or time.monotonic() - self._last_client_at < _IDLE_STOP

  def _capture_loop(self):
    while not self._stop.is_set():
      with self._cond:
        self._cond.wait_for(lambda: self._clients > 0 or self._stop.is_set())
      if self._stop.is_set():
        break
      # カメラが挿さっていないときは ffmpeg を起動しない（挿されるまで静かに待つ）
      if not os.path.exists(config.CAMERA_DEVICE):
        if not self._missing:
          print("[camera] カメラが見つかりません（挿されるまで待ちます）")
          self._missing = True
        self._stop.wait(_RETRY_DELAY)
        continue
      if self._missing:
        print("[camera] カメラが見つかりました")
        self._missing = False
      try:
        self._run_ffmpeg()
      except Exception as e:
        print("[camera] 取り込みエラー:", e)
      finally:
        self._kill_proc()
        with self._cond:
          self._frame = None
      if not self._stop.is_set() and self._wanted():
        self._stop.wait(_RETRY_DELAY)

  def _run_ffmpeg(self):
    cmd = ["nice", "-n", "10",   # 制御より優先度を下げる
           "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
           "-f", "v4l2", "-input_format", "mjpeg",
           "-video_size", config.CAMERA_SIZE, "-framerate", str(config.CAMERA_FPS),
           "-i", config.CAMERA_DEVICE,
           "-c:v", "copy", "-flush_packets", "1", "-f", "mpjpeg", "-"]
    self._proc = proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE)
    threading.Thread(target=self._log_stderr, args=(proc,), name="CameraStderr", daemon=True).start()
    with self._cond:
      self._last_frame_at = time.monotonic()
    got_frame = False
    if not self._quiet:
      print("[camera] 取り込み開始")

    out = proc.stdout
    while not self._stop.is_set():
      if not self._wanted():
        print("[camera] 見ている端末がいないので取り込みを止めます")
        return
      # 区切り行（--ffmpeg）まで読み飛ばす
      line = out.readline()
      if not line:
        break
      if not line.startswith(b"--"):
        continue
      length = None
      while True:
        line = out.readline()
        if not line:
          break
        line = line.strip()
        if not line:
          break
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
          length = int(value.strip())
      if length is None or not (0 < length <= _MAX_FRAME_BYTES):
        continue
      jpeg = out.read(length)
      if len(jpeg) != length:
        break
      with self._cond:
        self._frame = jpeg
        self._seq += 1
        self._last_frame_at = time.monotonic()
        self._cond.notify_all()
      if not got_frame:
        got_frame = True
        if self._quiet:
          print("[camera] 映像を受信しました（回復）")
          self._quiet = False
    if not self._quiet:
      print(f"[camera] ffmpeg が終了しました（終了コード {proc.poll()}）。カメラの接続を確認してください")
    if not got_frame and not self._quiet:
      # 1枚も取れずに終わった：やり直しのたびに同じエラーでログが埋まらないよう、回復するまで黙る
      print("[camera] 映像が取れません。回復するまでエラーの表示を止めます")
      self._quiet = True

  def _log_stderr(self, proc):
    for line in proc.stderr:
      text = line.decode("utf-8", "replace").strip()
      if text and not self._quiet:
        print("[camera][ffmpeg]", text)

  def _stall_watch(self):
    """カメラが固まって読み込みが返ってこない場合に ffmpeg を止め、再起動させる"""
    while not self._stop.wait(1.0):
      proc = self._proc
      if proc is None or proc.poll() is not None:
        continue
      with self._cond:
        stalled = time.monotonic() - self._last_frame_at > _FRAME_TIMEOUT
      if stalled:
        if not self._quiet:
          print("[camera] 映像が届かないので ffmpeg を再起動します")
        self._kill_proc()

  def _kill_proc(self):
    proc = self._proc
    if proc is None or proc.poll() is not None:
      return
    # 映像をコピーしているだけで後始末は不要。パイプ書き込みで止まっていると
    # SIGTERM では終わらないことがあるので、すぐ kill する
    try:
      proc.kill()
      proc.wait(timeout=2)
    except Exception:
      pass


class _Handler(BaseHTTPRequestHandler):
  camera: Camera = None
  timeout = 5   # 送信が詰まった端末はこの秒数で切る

  def do_GET(self):
    if self.path.split("?", 1)[0] != "/stream.mjpg":
      self.send_error(404)
      return
    cam = self.camera
    if not cam.add_client():
      self.send_error(503, "Too many viewers")
      return
    try:
      self.send_response(200)
      self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={_BOUNDARY}")
      self.send_header("Cache-Control", "no-store")
      self.send_header("Access-Control-Allow-Origin", "*")   # 操作画面（8000番）から読むため
      self.send_header("Connection", "close")
      self.end_headers()
      seq = 0
      while True:
        frame, seq = cam.wait_frame(seq, _FRAME_TIMEOUT + _RETRY_DELAY + 2)
        if frame is None:
          break   # 映像が来ない → 切断。画面側が「カメラ未接続」を出して再接続する
        self.wfile.write(f"--{_BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                         f"Content-Length: {len(frame)}\r\n\r\n".encode() + frame + b"\r\n")
    except (ConnectionError, OSError):
      pass
    finally:
      cam.remove_client()

  def log_message(self, fmt, *args):
    pass


if __name__ == "__main__":
  cam = Camera()
  cam.start()
  try:
    while True:
      time.sleep(1)
  except KeyboardInterrupt:
    pass
  finally:
    cam.stop()
    print("Exit")
