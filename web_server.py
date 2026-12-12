"""タブレット用のWebサーバー（Python標準ライブラリだけで動く）

- GET /      : 操作画面（static/index.html）
- GET /ws    : WebSocket。タブレット ⇔ ラズパイ のやり取り

タブレット → ラズパイ（JSON）
  {"type": "cmd", "x": -1〜1, "y": -1〜1}   50msごと（指を離していても 0,0 を送る＝生存確認）
  {"type": "stop"}                          停止ボタン
  {"type": "mode_request", "target": "gamepad" | "tablet"}
  {"type": "mode_confirm"} / {"type": "mode_cancel"}
  {"type": "time", "epoch_ms": <端末の現在時刻>}   接続時。ラズパイの時計合わせに使う（操作権を持つ端末のみ）

ラズパイ → タブレット（JSON）
  {"type": "status", ...ControlHub.get_status(), "is_owner": bool}   100msごと
  {"type": "msg", "ok": bool, "text": "..."}                         操作への返答

操作できるのは1台だけ（最初につないだ端末）。その端末が切れたら、次に指令を送ってきた端末が引き継ぐ。

端末が切れたときは、原因（ページを閉じた / Wi-Fi 切断 / 電波が届かない / Wi-Fi は生きている）を
推定してコンソールに出し、次に接続した端末にも知らせる（wifi_diag.py）。推定は記録用で、停止は原因によらず行う。
"""

import asyncio
import base64
import hashlib
import itertools
import json
import mimetypes
import struct
import threading
from pathlib import Path

import config
import timesync
import wifi_diag
from control import ControlHub, Mode

STATIC_DIR = Path(__file__).resolve().parent / "static"
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# ==================================================
# WebSocket フレーム処理（RFC 6455 の必要最小限）
# ==================================================
async def _read_frame(reader: asyncio.StreamReader):
  b1, b2 = await reader.readexactly(2)
  fin = b1 & 0x80
  opcode = b1 & 0x0F
  length = b2 & 0x7F
  if length == 126:
    (length,) = struct.unpack("!H", await reader.readexactly(2))
  elif length == 127:
    (length,) = struct.unpack("!Q", await reader.readexactly(8))
  if length > 64 * 1024:
    raise ValueError("frame too large")
  mask = await reader.readexactly(4) if b2 & 0x80 else None
  data = await reader.readexactly(length)
  if mask:
    data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
  if not fin:
    raise ValueError("fragmented frame is not supported")
  return opcode, data


def _encode_frame(opcode: int, payload: bytes) -> bytes:
  n = len(payload)
  if n < 126:
    header = struct.pack("!BB", 0x80 | opcode, n)
  elif n < 65536:
    header = struct.pack("!BBH", 0x80 | opcode, 126, n)
  else:
    header = struct.pack("!BBQ", 0x80 | opcode, 127, n)
  return header + payload


class _Client:
  _ids = itertools.count(1)

  def __init__(self, writer: asyncio.StreamWriter):
    self.id = next(self._ids)
    self.writer = writer
    self.closed = False

  def send_json(self, obj):
    if self.closed:
      return
    try:
      self.writer.write(_encode_frame(0x1, json.dumps(obj, ensure_ascii=False).encode()))
    except Exception:
      self.closed = True


# ==================================================
# サーバー本体
# ==================================================
class WebServer(threading.Thread):
  def __init__(self, hub: ControlHub, host: str = config.WEB_HOST, port: int = config.WEB_PORT):
    super().__init__(name="WebServer", daemon=True)
    self.hub = hub
    self.host = host
    self.port = port
    self._loop = None
    self._stop_event = None
    self._owner = None  # 操作権を持つ _Client
    self._last_disconnect = None  # 操作中の端末が最後に切れたときの原因（次に接続した端末へ知らせる）
    self.ready = threading.Event()

  # ---- スレッド制御 ----
  def run(self):
    asyncio.run(self._main())

  def stop(self):
    if self._loop is not None and self._stop_event is not None:
      self._loop.call_soon_threadsafe(self._stop_event.set)

  async def _main(self):
    self._loop = asyncio.get_running_loop()
    self._stop_event = asyncio.Event()
    server = await asyncio.start_server(self._on_connection, self.host, self.port)
    print(f"[web] http://<ラズパイのIP>:{self.port}/ で待ち受け中")
    self.ready.set()
    async with server:
      await self._stop_event.wait()

  # ---- HTTP ----
  async def _on_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    try:
      request_line = await asyncio.wait_for(reader.readline(), 10)
      if not request_line:
        return
      method, target, _ = request_line.decode("latin-1").split(" ", 2)
      headers = {}
      while True:
        line = await asyncio.wait_for(reader.readline(), 10)
        if line in (b"\r\n", b"\n", b""):
          break
        k, _, v = line.decode("latin-1").partition(":")
        headers[k.strip().lower()] = v.strip()

      path = target.split("?", 1)[0]
      if path == "/ws" and headers.get("upgrade", "").lower() == "websocket":
        await self._websocket(reader, writer, headers)
      elif method == "GET" and path == "/favicon.ico":
        writer.write(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
        await writer.drain()
      elif method == "GET":
        await self._static(writer, path)
      else:
        await self._simple(writer, 405, "Method Not Allowed")
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, ValueError):
      pass
    finally:
      try:
        writer.close()
        await writer.wait_closed()
      except Exception:
        pass

  async def _simple(self, writer, code: int, text: str):
    body = text.encode()
    writer.write(f"HTTP/1.1 {code} {text}\r\nContent-Type: text/plain\r\n"
                 f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
    await writer.drain()

  async def _static(self, writer, path: str):
    rel = "index.html" if path in ("/", "") else path.lstrip("/")
    file = (STATIC_DIR / rel).resolve()
    if not file.is_relative_to(STATIC_DIR) or not file.is_file():
      await self._simple(writer, 404, "Not Found")
      return
    body = file.read_bytes()
    ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype == "application/javascript":
      ctype += "; charset=utf-8"
    writer.write(f"HTTP/1.1 200 OK\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                 f"Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + body)
    await writer.drain()

  # ---- WebSocket ----
  async def _websocket(self, reader, writer, headers):
    key = headers.get("sec-websocket-key")
    if not key:
      await self._simple(writer, 400, "Bad Request")
      return
    accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode()).digest()).decode()
    writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                  f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n").encode())
    await writer.drain()

    client = _Client(writer)
    peer = writer.get_extra_info("peername")
    ip = peer[0] if peer else "?"
    if self._owner is None:
      self._take_ownership(client)
    print(f"[web] 端末{client.id}（{ip}）接続（{'操作' if self._owner is client else '閲覧のみ'}）")

    loop = asyncio.get_running_loop()
    # 切断原因の推定に使う MAC アドレス（接続中に調べておく。失敗しても操作には影響しない）
    mac_task = loop.run_in_executor(None, wifi_diag.mac_of, ip)

    sender = asyncio.create_task(self._status_sender(client))
    end = "wifi"   # 切れ方："closed" = タブレットが自分で閉じた / "wifi" = 届かなくなった・途切れた
    try:
      while True:
        # 一定時間何も届かなければ、Wi-Fiが切れたとみなして接続を閉じる
        opcode, data = await asyncio.wait_for(_read_frame(reader), config.WEB_CLIENT_TIMEOUT)
        if opcode == 0x8:      # close
          writer.write(_encode_frame(0x8, b""))
          end = "closed"
          break
        if opcode == 0x9:      # ping
          writer.write(_encode_frame(0xA, data))
        elif opcode == 0x1:    # text
          self._on_message(client, data)
        await writer.drain()
    except ValueError:
      end = "bad"
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
      pass
    finally:
      client.closed = True
      sender.cancel()
      was_owner = self._owner is client
      if was_owner:
        self._owner = None
        self.hub.update_command(Mode.TABLET, 0.0, 0.0)

    # ここから下は記録だけ（停止の処理は上で済んでいる）
    try:
      if end == "closed":
        cause = "タブレットが接続を閉じました（ページを閉じた・再読み込みした）"
      elif end == "bad":
        cause = "不正なデータを受信したため切断しました"
      else:
        mac = await mac_task
        cause = await loop.run_in_executor(None, wifi_diag.diagnose, mac)
    except Exception as e:
      cause = f"不明（判定中にエラー：{e!r}）"
    print(f"[web] 端末{client.id}（{ip}）切断：{cause}")
    if was_owner and end != "closed":
      if self._owner is not None:
        # 判定している間に、別の端末がもう操作権を引き継いでいた
        self._owner.send_json({"type": "msg", "ok": False, "text": f"前回の切断：{cause}"})
      else:
        self._last_disconnect = cause

  def _take_ownership(self, client: _Client):
    self._owner = client
    self.hub.require_neutral(Mode.TABLET, "タブレットが接続されました：スティックは中央から操作してください")
    # 前回、操作中の端末が切れていたら、その原因を新しく操作する端末に知らせる
    if self._last_disconnect is not None:
      client.send_json({"type": "msg", "ok": False, "text": f"前回の切断：{self._last_disconnect}"})
      self._last_disconnect = None

  async def _status_sender(self, client: _Client):
    try:
      while not client.closed:
        status = self.hub.get_status()
        status["type"] = "status"
        status["is_owner"] = self._owner is client
        client.send_json(status)
        await client.writer.drain()
        await asyncio.sleep(0.1)
    except (asyncio.CancelledError, ConnectionError):
      pass

  def _on_message(self, client: _Client, data: bytes):
    try:
      msg = json.loads(data)
      kind = msg.get("type")
    except (ValueError, AttributeError):
      return

    # 停止ボタンは操作権に関係なく、どのモードでも効く
    if kind == "stop":
      self.hub.emergency_stop("タブレットの停止ボタンで停止しました")
      client.send_json({"type": "msg", "ok": True, "text": "停止しました"})
      return

    if self._owner is None and kind == "cmd":
      self._take_ownership(client)
      print(f"[web] 端末{client.id} が操作権を引き継ぎました")
    if self._owner is not client:
      return

    if kind == "cmd":
      try:
        x, y = float(msg.get("x", 0)), float(msg.get("y", 0))
      except (TypeError, ValueError):
        return
      if x != x or y != y:  # NaN 対策
        x = y = 0.0
      self.hub.update_command(Mode.TABLET, x, y)
    elif kind == "mode_request":
      try:
        target = Mode(msg.get("target"))
      except ValueError:
        return
      ok, text = self.hub.request_mode_change(Mode.TABLET, target)
      client.send_json({"type": "msg", "ok": ok, "text": text})
    elif kind == "mode_confirm":
      ok, text = self.hub.confirm_mode_change(Mode.TABLET)
      client.send_json({"type": "msg", "ok": ok, "text": text})
    elif kind == "mode_cancel":
      self.hub.cancel_mode_change(Mode.TABLET)
      client.send_json({"type": "msg", "ok": True, "text": "切替を取り消しました"})
    elif kind == "time":
      # 操作権を持つ端末の時刻で、ラズパイの時計を合わせる（コマンド実行に時間がかかるので別スレッド）
      self._loop.run_in_executor(None, timesync.apply, msg.get("epoch_ms"), f"端末{client.id}")
