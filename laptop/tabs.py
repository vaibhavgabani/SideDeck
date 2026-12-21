"""Link to the browser extension: media in every tab, tab video, and Gemini."""
import json
import os

import gi
gi.require_version("Soup", "3.0")
from gi.repository import GLib, Soup

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "extension.json")) as _f:
    EXTENSION = json.load(_f)              # written by browser-extension/pack.py
ORIGIN = "chrome-extension://" + EXTENSION["id"]
PORT = 7392


class Tabs:
    """Accepts only our own extension: browsers do not let web pages fake this Origin."""

    def __init__(self, changed, art, frame, answer, caption):
        self.changed, self.art, self.frame, self.answer, self.caption = changed, art, frame, answer, caption
        self.conns = {}                    # connection -> its tabs
        self.names = {}                    # connection -> (number, browser)
        self.count = 0
        self.server = Soup.Server()
        self.server.add_websocket_handler("/tabs", ORIGIN, None, self._open)
        self.server.listen_local(PORT, Soup.ServerListenOptions.IPV4_ONLY)

    def _open(self, _s, _m, _p, ws):
        ws.set_max_incoming_payload_size(4 << 20)
        self.count += 1
        self.conns[ws], self.names[ws] = [], (self.count, "")
        ws.connect("message", self._message)
        ws.connect("closed", self._closed)

    def _closed(self, ws):
        self.conns.pop(ws, None)
        self.names.pop(ws, None)
        self.changed()

    def _message(self, ws, kind, data):
        if kind == Soup.WebsocketDataType.BINARY:
            raw = data.get_data()
            if len(raw) > 5:
                self.frame(raw[1:], raw[0] == 1)
            return
        try:
            m = json.loads(data.get_data())
            if m["t"] == "tabs":
                n, browser = self.names[ws]
                self.conns[ws] = [{**t, "id": f"{n}/{t['id']}", "browser": browser}
                                  for t in m["tabs"] if isinstance(t, dict) and "id" in t]
                self.changed()
            elif m["t"] == "hello":
                self.names[ws] = (self.names[ws][0], str(m.get("browser", "")))
            elif m["t"] == "caption":
                self.caption(str(m.get("text", ""))[:600], bool(m.get("ok")))
            elif m["t"] == "answer":
                self.answer(str(m.get("text", ""))[:20000], bool(m.get("done")), bool(m.get("error")))
            elif m["t"] == "art":
                self.art(m.get("url", ""), m.get("data", ""))
        except (ValueError, KeyError, TypeError, AttributeError):
            pass

    def list(self):
        return [t for tabs in self.conns.values() for t in tabs]

    def send(self, tab_id, cmd, value=None):
        for ws, tabs in self.conns.items():
            if any(t["id"] == tab_id for t in tabs):
                ws.send_text(json.dumps({"id": tab_id.split("/", 1)[1], "cmd": cmd, "value": value}))

    def ask(self, text):
        """Send a question to Gemini, in Chrome if it is connected. False when no browser is."""
        ws = next(iter(sorted(self.names, key=lambda w: self.names[w][1] != "chrome")), None)
        if ws:
            ws.send_text(json.dumps({"cmd": "ask", "value": text}))
        return bool(ws)
