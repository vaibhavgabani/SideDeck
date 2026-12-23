"""Local socket server for the devices.

Listens on 127.0.0.1 only. Devices reach it through the ADB tunnel and must present the pairing token.
Direct Wi-Fi connections (direct.py) are opened by the laptop, already trusted, and handed in with adopt().
"""
import hmac
import json
import queue
import socket
import struct
import threading
import time

from gi.repository import GLib

PORT = 7391


def _read(sock, n):
    data = b""
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise ConnectionError
        data += part
    return data


class Client:
    """One device: its control socket, its video socket, and what it is currently used for."""

    def __init__(self, key, name):
        self.key, self.name = key, name
        self.version, self.pin = 0, ""
        self.ctl = self.video = None
        self.mode, self.wanted, self.cap = "off", None, None
        self.panel, self.art_url, self.drop_timer = {}, None, 0
        self.direct = False                # connected over Wi-Fi without ADB
        self.view = "video"                # what the deck shows: video, art or lyrics
        self._out = queue.Queue(300)
        self._frames = queue.Queue()
        self._sent, self._seq = {}, 0
        self._shown, self._lat = 0, []
        self.need_key = True
        threading.Thread(target=self._pump, daemon=True).start()
        threading.Thread(target=self._writer, daemon=True).start()

    @property
    def active(self):
        return bool(self.ctl) and self.mode != "off"

    def send(self, msg):
        """Never blocks: a writer thread does the sending, and a device that stops reading is dropped."""
        c = self.ctl
        if c:
            data = json.dumps(msg).encode()
            try:
                self._out.put_nowait((c, struct.pack(">I", len(data)) + data))
            except queue.Full:
                c.close()

    def _writer(self):
        while True:
            c, data = self._out.get()
            if c is self.ctl:
                try:
                    c.sendall(data)
                except OSError:
                    c.close()

    # ---- video -------------------------------------------------------------
    def _received(self):
        if self.cap:
            self.cap.frame_done()

    def attach_video(self, c):
        old, self.video = self.video, None
        if old:
            old.close()
        while not self._frames.empty():
            self._frames.get()
        self._sent.clear()
        self.need_key = True
        self.video = c

    def read_video(self, c):
        while True:                        # device answers: 'r' received, 'o' shown
            kind, seq = struct.unpack(">cI", _read(c, 5))
            if kind == b"r":
                self._received()
            else:
                t = self._sent.pop(seq, None)
                self._shown += 1
                if t:
                    self._lat.append(time.monotonic() - t)

    def push_frame(self, data, key):
        self._frames.put((data, key))

    @property
    def backlog(self):
        return self._frames.qsize()

    def _pump(self):
        while True:
            data, key = self._frames.get()
            c = self.video
            if not c or (self.need_key and not key):
                self._received()
                continue
            self.need_key = False
            self._seq += 1
            self._sent[self._seq] = time.monotonic()
            try:
                c.sendall(struct.pack(">II", len(data), self._seq) + data)
            except OSError:
                self._received()

    def stats(self):
        """(frames shown, median send-to-shown ms) since the last call."""
        n, lat = self._shown, sorted(self._lat)
        self._shown, self._lat = 0, []
        return n, round(lat[len(lat) // 2] * 1000) if lat else 0


class Server:
    def __init__(self, token, on_message, on_link, on_video, on_audio):
        self.on_audio = on_audio           # called in the connection's own thread
        self.token, self.on_message, self.on_link, self.on_video = token, on_message, on_link, on_video
        self.clients = {}
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", PORT))
        self.sock.listen(8)
        threading.Thread(target=self._accept, daemon=True).start()

    def client(self, key, name=""):
        c = self.clients.get(key)
        if not c:
            c = self.clients[key] = Client(key, name)
        c.name = name or c.name
        return c

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def adopt(self, c, key):
        """A connection to a device whose certificate was already checked."""
        self._serve(c, key)

    def _serve(self, c, trusted=None):
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        c.settimeout(8)
        try:
            n = struct.unpack(">I", _read(c, 4))[0]
            if n > 1024:
                raise ValueError
            hello = json.loads(_read(c, n))
            if not trusted and not hmac.compare_digest(str(hello.get("token", "")), self.token):
                raise ValueError
            key = trusted or str(hello["id"])[:64]
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            c.close()
            return
        c.stay() if trusted else c.settimeout(None)
        client = self.client(key, str(hello.get("name", ""))[:40])
        try:
            role = hello.get("role")
            if role == "video":
                self._video(client, c)
            elif role in ("speaker", "mic"):
                self.on_audio(client, role, c)
            else:
                client.direct, client.version = bool(trusted), int(hello.get("v", 0))
                client.pin = "" if trusted else str(hello.get("pin", ""))
                self._control(client, c)
        except (OSError, ValueError, TypeError):
            pass
        finally:
            c.close()

    def _control(self, client, c):
        old, client.ctl = client.ctl, c
        if old:
            old.close()
        GLib.idle_add(self.on_link, client, True)
        try:
            while True:
                n = struct.unpack(">I", _read(c, 4))[0]
                if n > 65536:
                    raise ValueError
                msg = json.loads(_read(c, n))
                if isinstance(msg, dict):
                    GLib.idle_add(self._dispatch, client, msg, priority=GLib.PRIORITY_HIGH)
        finally:
            if client.ctl is c:
                client.ctl = None
                GLib.idle_add(self.on_link, client, False)

    def _dispatch(self, client, msg):
        try:
            self.on_message(client, msg)
        except (KeyError, TypeError, ValueError, GLib.Error) as e:
            print("Ignored message:", type(e).__name__, e)
        return False

    def _video(self, client, c):
        client.attach_video(c)
        GLib.idle_add(self.on_video, client, True)
        try:
            client.read_video(c)
        finally:
            if client.video is c:
                client.video = None
                GLib.idle_add(self.on_video, client, False)

    def close(self):
        self.sock.close()
