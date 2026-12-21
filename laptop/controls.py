"""Music players (MPRIS), volume, microphone, brightness and favourite apps."""
import base64
import os
import re
import subprocess
import threading
from urllib.parse import unquote, urlparse

from gi.repository import Gio, GLib, GdkPixbuf, Gtk, Gdk

MPRIS = "org.mpris.MediaPlayer2"
MPATH = "/org/mpris/MediaPlayer2"
PROPS = "org.freedesktop.DBus.Properties"
POWER = ("org.gnome.SettingsDaemon.Power", "/org/gnome/SettingsDaemon/Power")
SINK, MIC = "@DEFAULT_AUDIO_SINK@", "@DEFAULT_AUDIO_SOURCE@"


def _run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


class Controls:
    def __init__(self, bus, changed, tabs=None, audio_changed=lambda: None):
        self.audio_changed = audio_changed
        self.bus, self.changed, self.tabs = bus, changed, tabs
        self.recent = []                   # browser tabs, last played first
        self.chosen = None
        self.last_active = None
        self.pending = 0
        bus.signal_subscribe(None, PROPS, "PropertiesChanged", MPATH, None, 0, self._player_signal)
        bus.signal_subscribe(None, MPRIS + ".Player", "Seeked", MPATH, None, 0, lambda *_: self.poke())
        bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                             None, MPRIS, Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE, lambda *_: self.poke())
        bus.signal_subscribe(POWER[0], PROPS, "PropertiesChanged", POWER[1], None, 0, lambda *_: self.poke())
        threading.Thread(target=self._watch_audio, daemon=True).start()

    def poke(self):
        """Coalesce bursts of change signals into one update."""
        if not self.pending:
            self.pending = GLib.timeout_add(120, self._fire)

    def _fire(self):
        self.pending = 0
        self.changed()
        return False

    def _player_signal(self, _c, sender, *_):
        self.last_active = sender
        self.poke()

    def _watch_audio(self):
        try:
            self.audio = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE, text=True,
                                          env={**os.environ, "LC_ALL": "C"})
        except OSError:
            return
        for line in self.audio.stdout:
            if re.search(r"on (sink|source|server|card) ", line):
                self.audio_changed()
                GLib.idle_add(self.poke)

    def close(self):
        if getattr(self, "audio", None):
            self.audio.terminate()

    # ---- music -------------------------------------------------------------
    def _get(self, name, iface):
        return self.bus.call_sync(name, MPATH, PROPS, "GetAll", GLib.Variant("(s)", (iface,)),
                                  None, 0, 800, None).unpack()[0]

    def players(self):
        names = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                   "ListNames", None, None, 0, 2000, None).unpack()[0]
        out = []
        for n in names:
            if not n.startswith(MPRIS + "."):
                continue
            try:
                p = self._get(n, MPRIS + ".Player")
                ident = self._get(n, MPRIS).get("Identity") or n.split(".")[3]
                owner = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                           "GetNameOwner", GLib.Variant("(s)", (n,)), None, 0, 800, None).unpack()[0]
            except GLib.Error:
                continue
            out.append((n, ident, p, owner))
        return out

    def _all(self):
        """Every player in one shape. With the extension, Brave's tabs replace its single player."""
        tabs = self.tabs.list() if self.tabs else []
        out = []
        for t in tabs:
            if t.get("playing") and self.recent[:1] != [t["id"]] and not any(
                    x["playing"] for x in tabs if x["id"] in self.recent[:1]):
                self.recent = [t["id"]] + [i for i in self.recent if i != t["id"]]
            out.append({"id": "tab:" + t["id"], "player": t["browser"].title() or "Browser", "rank": t["id"] in self.recent[:1],
                        **{k: t.get(k) for k in ("title", "artist", "playing", "position", "length",
                                                 "seek", "next", "prev", "art", "vw", "vh", "live")}})
        for name, ident, p, owner in self.players():
            if name.split(".")[3] in {{"chrome": "chromium"}.get(t["browser"], t["browser"]) for t in tabs}:
                continue                   # that browser already lists its tabs
            md = p.get("Metadata", {})
            artist = md.get("xesam:artist") or []
            out.append({"id": name, "player": ident, "rank": owner == self.last_active,
                        "title": str(md.get("xesam:title", "")),
                        "artist": ", ".join(artist) if isinstance(artist, list) else str(artist),
                        "playing": p.get("PlaybackStatus") == "Playing",
                        "length": int(md.get("mpris:length", 0) or 0) // 1000,
                        "position": int(p.get("Position", 0) or 0) // 1000,
                        "next": bool(p.get("CanGoNext")), "prev": bool(p.get("CanGoPrevious")),
                        "seek": bool(p.get("CanSeek")) and bool(md.get("mpris:length")),
                        "art": str(md.get("mpris:artUrl", "")), "track": str(md.get("mpris:trackid", ""))})
        return out

    def media(self):
        ps = [p for p in self._all() if p["title"] or p["playing"]]
        if not ps:
            return {"players": []}
        cur = next((p for p in ps if p["id"] == self.chosen), None)
        if not cur or not cur["playing"]:
            cur = next((p for p in ps if p["playing"] and p["rank"]), None) or next(
                (p for p in ps if p["playing"]), None) or cur or max(ps, key=lambda p: p["rank"])
        return {**cur, "players": [{"id": p["id"], "title": p["title"] or p["player"], "artist": p["artist"],
                                    "playing": p["playing"]} for p in ps]}

    def media_cmd(self, cmd, value=None):
        m = self.media()
        if cmd == "pick":                  # tapped in the list: play it alone, or pause it
            m = next((p for p in self._all() if p["id"] == value), None)
            if not m:
                return
            self.chosen, cmd = m["id"], "toggle"
            if not m["playing"]:
                for p in self._all():
                    if p["playing"] and p["id"] != m["id"]:
                        self._send(p, "toggle")
        if m.get("id"):
            self._send(m, cmd, value)
            GLib.timeout_add(400, lambda: self.poke())

    def _send(self, m, cmd, value=None):
        if m["id"].startswith("tab:"):
            return self.tabs.send(m["id"][4:], cmd, value)
        # Plain YouTube videos offer no next/previous. Jumping to the end lets autoplay move on.
        if cmd == "next" and not m["next"] and m["seek"]:
            cmd, value = "seek", max(0, m["length"] - 700)
        elif cmd == "prev" and not m["prev"] and m["seek"]:
            cmd, value = "seek", 0
        elif cmd == "skip":                # YouTube ignores the size of a relative skip
            cmd, value = "seek", max(0, min(m["length"] - 700, m["position"] + int(value)))
        args, method = None, {"toggle": "PlayPause", "next": "Next", "prev": "Previous"}.get(cmd)
        if cmd == "seek":
            method, args = "SetPosition", GLib.Variant("(ox)", (m["track"] or "/", int(value) * 1000))
        if method:
            self.bus.call(m["id"], MPATH, MPRIS + ".Player", method, args, None, 0, 2000, None, None)

    @staticmethod
    def art(url):
        """Album art as base64 JPEG. Only local files that the player itself wrote are read."""
        u = urlparse(url)
        if u.scheme != "file":
            return ""
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(unquote(u.path), 640, 640, True)
            return base64.b64encode(pb.save_to_bufferv("jpeg", ["quality"], ["85"])[1]).decode()
        except GLib.Error:
            return ""

    # ---- volume, mic, brightness -------------------------------------------
    @staticmethod
    def _vol(target):
        out = _run("wpctl", "get-volume", target)
        m = re.search(r"([\d.]+)", out)
        return (round(float(m.group(1)) * 100) if m else -1), "MUTED" in out

    def system(self):
        vol, muted = self._vol(SINK)
        mic, mic_muted = self._vol(MIC)
        try:
            bright = self.bus.call_sync(*POWER, PROPS, "Get", GLib.Variant(
                "(ss)", (POWER[0] + ".Screen", "Brightness")), None, 0, 1000, None).unpack()[0]
        except GLib.Error:
            bright = -1
        return {"volume": vol, "muted": muted, "mic": mic >= 0, "micMuted": mic_muted, "brightness": bright}

    def set_volume(self, v):
        v = max(0, min(100, int(v)))
        _run("wpctl", "set-volume", SINK, f"{v}%")
        if v:
            _run("wpctl", "set-mute", SINK, "0")

    def toggle_mute(self):
        _run("wpctl", "set-mute", SINK, "toggle")

    def toggle_mic(self):
        _run("wpctl", "set-mute", MIC, "toggle")

    def set_brightness(self, v):
        v = max(5, min(100, int(v)))
        self.bus.call(*POWER, PROPS, "Set", GLib.Variant(
            "(ssv)", (POWER[0] + ".Screen", "Brightness", GLib.Variant("i", v))), None, 0, 2000, None, None)

    # ---- apps (the ones pinned to the Ubuntu dock) ---------------------------
    @staticmethod
    def _favourites():
        ids = Gio.Settings.new("org.gnome.shell").get_strv("favorite-apps")
        installed = {a.get_id(): a for a in Gio.AppInfo.get_all()}
        return [installed[i] for i in ids if i in installed]

    def apps(self):
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        out = []
        for a in self._favourites()[:12]:
            icon = ""
            try:
                p = theme.lookup_by_gicon(a.get_icon(), 96, 1, Gtk.TextDirection.NONE, 0).get_file().get_path()
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(p, 96, 96, True)
                icon = base64.b64encode(pb.save_to_bufferv("png", [], [])[1]).decode()
            except (GLib.Error, AttributeError, TypeError):
                pass
            out.append({"id": a.get_id(), "name": a.get_display_name(), "icon": icon})
        return out

    def launch(self, app_id):
        for a in self._favourites():
            if a.get_id() == app_id:
                a.launch(None, Gdk.Display.get_default().get_app_launch_context())
