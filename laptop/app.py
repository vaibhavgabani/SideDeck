#!/usr/bin/python3
"""SideDeck: use a tablet or phone as an extra monitor, a mirror, or a touch control deck."""
import json
import os
import secrets
import signal
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import browsers
from audio import Audio
from bluetooth import Bluetooth
from capture import Capture
from controls import Controls
from devices import ALLOW, PKG, Devices, scan
from direct import Direct
from hid import AdbHid, BluetoothHid
from link import Server
from sharing import OPPOSITE, Sharing
from tabs import Tabs

OPEN_APP = "Open SideDeck on it, on the same Wi-Fi"
APP_ID = "io.github.vaibhavgabani.SideDeck"
CONF = os.path.join(GLib.get_user_config_dir(), "sidedeck", "config.json")
AUTOSTART = os.path.join(GLib.get_user_config_dir(), "autostart", APP_ID + ".desktop")
MODES = ["control", "extend", "duplicate"]
MODE_NAMES = ["Control deck", "Extra monitor", "Duplicate screen"]
POSITIONS = ["right", "left", "above", "below"]
SCALES = [1.0, 1.25, 1.5, 2.0]
QUALITY = ["sharp", "balanced", "light"]
KEYS = {"overview": [125], "ws_prev": [125, 104], "ws_next": [125, 109], "switch": [56, 15],
        "screenshot": [99], "full": [87], "copy": [29, 46], "paste": [29, 47], "undo": [29, 44]}


def load():
    try:
        with open(CONF) as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    return {"position": "right", "scale": 1.0, "quality": "balanced", "devices": {},
            "share": False, "paired": False,
            "token": secrets.token_hex(24), **cfg}


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win = None
        self.busy = False                  # one ADB job at a time
        self.reachable, self.waiting, self.new, self.notes = {}, [], {}, {}
        self.near, self.dialing, self.asking = [], False, None
        self.pairable, self.code, self.starting = {}, "", None
        self.watching, self.reading, self.ticks = None, None, 0

    # ---- lifecycle ---------------------------------------------------------
    def do_startup(self):
        Adw.Application.do_startup(self)
        self.cfg = load()
        self.save()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.devices = Devices(self.cfg, self.save)
        self.server = Server(self.cfg["token"], self.on_message, self.on_link, self.on_video,
                             lambda *a: self.audio.serve(*a))
        self.audio = Audio(self.clients, lambda: self.controls.poke())
        self.direct = Direct(os.path.dirname(CONF), self.cfg["devices"], self.save, self.server.adopt)
        self.tabs = Tabs(lambda: self.controls.poke(), self.on_tab_art, self.on_tab_frame, self.on_answer, self.on_caption)
        self.controls = Controls(self.bus, self.push_state, self.tabs, self.audio.dirty)
        self.bt = Bluetooth(self.controls.poke)
        self.share, self.bt_hid, self.adb_hids = None, None, {}
        browsers.refresh()
        self.hold()
        self.start_sharing()
        GLib.timeout_add_seconds(2, self.tick)
        GLib.timeout_add_seconds(10, self.keep_tunnels)
        GLib.timeout_add_seconds(3, self.watch_pairing)
        GLib.timeout_add_seconds(3, self.keep_direct)
        GLib.timeout_add_seconds(15, self.look_around)
        for s in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, s, self.quit_all)
        self.keep_tunnels()

    def do_command_line(self, cl):
        if "--switch" in cl.get_arguments():
            self.switch_control()
        elif "--background" not in cl.get_arguments():
            if not self.win:
                self.build()
            self.win.present()
        return 0

    def save(self):
        os.makedirs(os.path.dirname(CONF), exist_ok=True)
        fd = os.open(CONF + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.cfg, f, indent=1)
        os.replace(CONF + ".tmp", CONF)

    def quit_all(self, *_):
        if self.share:
            self.share.close()
        if self.bt_hid:
            self.bt_hid.close()
        self.audio.close()
        for c in self.clients():
            self.set_mode(c, "off")
        self.controls.close()
        self.server.close()
        self.quit()
        return False

    def clients(self):
        return list(self.server.clients.values())

    # ---- connection --------------------------------------------------------
    def bg(self, work, done):
        def run():
            r = work()
            GLib.idle_add(lambda: done(r) and False)
        threading.Thread(target=run, daemon=True).start()

    def keep_tunnels(self):
        """Quietly keep saved devices reachable, so they can also connect from their side."""
        if self.busy:
            return True
        self.busy = True
        idle = [k for k in self.devices.saved
                if not (k in self.server.clients and self.server.clients[k].ctl)]

        def work():
            for k in idle:
                self.devices.tunnel(k)
            return self.devices.online()

        def done(r):
            self.busy = False
            if r != (self.reachable, self.waiting):
                self.reachable, self.waiting = r
                self.refresh()
        self.bg(work, done)
        return True

    # ---- direct Wi-Fi link -------------------------------------------------------
    def keep_direct(self):
        """Reconnect paired devices as soon as SideDeck is open on them."""
        away = [k for k, d in self.devices.saved.items()
                if d.get("pin") and not (k in self.server.clients and self.server.clients[k].ctl)]
        if away and not self.dialing:
            self.dialing = True

            def done(_r):
                self.dialing = False
            self.bg(lambda: [self.direct.reach(k) for k in away], done)
        return True

    def look_around(self):
        """While the window is open, notice new devices that have SideDeck open."""
        if self.win and self.win.get_visible() and not self.asking:
            self.bg(self.direct.discover, self.set_near)
        return True

    def set_near(self, found):
        pins = {d.get("pin") for d in self.devices.saved.values()}
        near = [r for r in found if r["pin"] not in pins]
        if near != self.near:
            self.near = near
            self.refresh()

    def pair_direct(self, ip, note):
        """Show the same code on both screens; paired once the user confirms it on both."""
        if self.asking:
            return
        self.asking = ip
        self.notes[note] = "Look at both screens"
        self.refresh()

        def begin():
            try:
                return self.direct.pair(ip, GLib.get_host_name())
            except (OSError, ValueError, KeyError) as e:
                return str(e) if isinstance(e, ValueError) else OPEN_APP

        def ask(p):
            self.notes.pop(note, None)
            if isinstance(p, str):
                self.asking = None
                self.notes[note] = p
                return self.refresh()
            dlg = Adw.MessageDialog(transient_for=self.win, heading=f"{p.code[:3]} {p.code[3:]}",
                                    body=f"Does {p.name} show the same number? Confirm on both screens.")
            dlg.add_response("no", "Different")
            dlg.add_response("yes", "Same number")
            dlg.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)

            def answer(_d, choice):
                self.notes[note] = "Now confirm on the device" if choice == "yes" else "Cancelled"
                self.refresh()
                self.bg(lambda: p.finish(choice == "yes"), finished)

            def finished(ok):
                self.asking = None
                self.notes.pop(note, None)
                if ok:
                    self.direct.trust(p.key, p.name, p.sock.peer, ip)
                    self.near = [n for n in self.near if n["pin"] != p.sock.peer]
                    self.start(p.key)
                else:
                    self.notes[note] = "Not paired"
                    self.refresh()
            dlg.connect("response", answer)
            dlg.present()
        self.bg(begin, ask)

    def watch_pairing(self):
        """While the window is open, notice phones showing their wireless pairing screen."""
        if self.win and self.win.get_visible() and not getattr(self, "looking", False):
            self.looking = True

            def done(found):
                self.looking = False
                if set(found) != set(self.pairable):
                    self.pairable, self.code = found, ""
                    self.refresh()
            self.bg(lambda: self.devices.nearby()[1], done)
        return True

    def pair_phone(self, key):
        code = "".join(c for c in self.code if c.isdigit())
        if len(code) != 6:
            self.notes["pair" + key] = "Type the 6 digits shown on the phone"
            return self.refresh()
        self.code = ""
        self.notes["pair" + key] = "Pairing…"
        self.refresh()

        def done(err):
            self.notes.pop("pair" + key, None)
            if err:
                self.notes["pair" + key] = err
                return self.refresh()
            self.pairable = {}
            self.start(key)
        self.bg(lambda: self.devices.pair(key, code), done)

    def start(self, key, mode="control", ip=None):
        """Started from the laptop: connect, install if needed, open the app there, switch mode."""
        c = self.server.clients.get(key)
        if c and c.ctl and (c.direct or self.devices.current(key)):
            return self.set_mode(c, mode)
        close = next((n["ip"] for n in self.near if n["key"] == key), None)
        if close and key not in self.reachable and not self.devices.saved.get(key, {}).get("pin"):
            return self.pair_direct(close, key)
        if key == self.starting:
            return                         # already on its way; a second press must not queue another
        if self.busy:
            GLib.timeout_add(400, lambda: self.start(key, mode, ip) and False)
            return
        self.busy, self.starting = True, key
        self.notes[key] = "Connecting. Unlock it and approve anything it asks"
        self.refresh()

        def work():
            k, err = self.devices.add_wifi(ip, self.new.get(ip, "")) if ip else (key, "")
            if err:
                return k, err
            self.server.client(k).wanted = mode
            if k not in self.devices.online()[0] and self.devices.saved.get(k, {}).get("pin"):
                return k, "" if self.direct.reach(k, True) else OPEN_APP
            return k, self.devices.open(k, self.cfg["token"])

        def done(r):
            k, err = r
            self.busy, self.starting = False, None
            self.notes.pop(key, None)
            if ip and k:
                self.new.pop(ip, None)
            if err:
                self.notes[k or key] = err
                if k:
                    self.server.client(k).wanted = None
            self.refresh()
        self.bg(work, done)

    def on_link(self, c, up):
        d = self.devices.saved.setdefault(c.key, {})
        if c.name and d.get("name") != c.name:
            d["name"] = c.name
            self.save()
        if c.drop_timer:
            GLib.source_remove(c.drop_timer)
            c.drop_timer = 0
        if up and c.pin and len(c.pin) == 64 and not c.direct:
            # Connected through ADB, which is already trusted: swap certificates so ADB can be turned off later.
            self.direct.trust(c.key, c.name, c.pin)
            c.send({"t": "pin", "pin": self.direct.mine, "host": GLib.get_host_name()})
        if up:
            c.art_url = None
            self.notes.pop(c.key, None)
            c.send({"t": "apps", "apps": self.controls.apps()})
            if c.wanted:
                mode, c.wanted = c.wanted, None
                self.set_mode(c, mode)
            self.audio.resume(c)
            self.push_state()              # otherwise the device shows this laptop in its list
        elif c.mode != "off":
            # Short Wi-Fi drops keep the monitor alive so windows do not jump around.
            c.drop_timer = GLib.timeout_add_seconds(12, self._dropped, c)
        self.refresh()

    def _dropped(self, c):
        c.drop_timer = 0
        if not c.ctl:
            self.set_mode(c, "off")
        return False

    def on_video(self, c, up):
        if c.cap:
            c.cap.set_client(up)
        if up and self.watching:
            self.tabs.send(self.watching, "key")
        self.sync_watch()

    def set_mode(self, c, mode, force=False):
        if mode == c.mode and c.cap and not force:
            return self.push_state()
        if c.cap:
            c.cap.stop()
            c.cap = None
        if mode == "off":
            self.audio.gone(c)
        c.mode = mode
        self.notes.pop(c.key, None)
        if mode != "off":
            def closed(why):
                c.cap, c.mode = None, "off"
                self.notes[c.key] = why
                self.push_state()
                self.refresh()
            try:
                c.cap = Capture(self.bus, mode, self.cfg, c.push_frame, closed)
            except (GLib.Error, StopIteration) as e:
                c.mode = "off"
                self.notes[c.key] = f"GNOME refused: {getattr(e, 'message', e)}"
        self.sync_sharing()
        self.push_state()
        self.refresh()

    # ---- one mouse and keyboard for everything ---------------------------------
    def start_sharing(self):
        if not self.cfg["share"]:
            if self.share:
                self.share.close()
            for h in self.adb_hids.values():
                h.close()
            if self.bt_hid:
                self.bt_hid.close()
            self.share, self.bt_hid, self.adb_hids = None, None, {}
            return
        try:
            self.share = self.share or Sharing(self.bus, self.refresh)
            self.bt_hid = self.bt_hid or BluetoothHid(self.sync_sharing)
            if self.cfg["paired"]:
                self.bt_hid.start()
        except (GLib.Error, OSError) as e:
            print("Sharing is not available:", e, flush=True)
        self.sync_sharing()

    def sync_sharing(self):
        """First device sits behind the edge chosen under 'Placed', the next ones behind the other edges."""
        if not self.share:
            return
        if self.bt_hid and self.bt_hid.ok and not self.cfg["paired"]:
            self.cfg["paired"] = True
            self.save()
        for c in self.clients():
            if c.active and c.key not in self.adb_hids and c.name != "FydeOS" and c.key in self.reachable:
                self.adb_hids[c.key] = None        # being set up

                def ready(h, k=c.key):
                    self.adb_hids[k] = h
                    self.sync_sharing()
                self.bg(lambda serial=self.reachable[c.key]: AdbHid(self.devices.adb, serial, PKG), ready)
            elif not c.active and self.adb_hids.get(c.key):
                self.adb_hids.pop(c.key).close()
        hids = ([self.bt_hid] if self.bt_hid and self.bt_hid.ok else []) + [h for h in self.adb_hids.values() if h and h.ok]
        p = self.cfg["position"]
        edges = [p, OPPOSITE[p], *(e for e in POSITIONS if e not in (p, OPPOSITE[p]))]
        try:
            self.share.set_targets(list(zip(edges, hids)))
        except GLib.Error as e:
            print("Sharing:", e.message, flush=True)
        self.refresh()

    def switch_control(self):
        """Ctrl+Alt+S: slide the pointer over to the first device, or bring it back."""
        if not self.share or not self.share.targets:
            return
        if self.share.active is not None:
            return self.share.back()
        dx, dy = {"right": (120, 0), "left": (-120, 0), "above": (0, -120), "below": (0, 120)}[self.share.targets[0][0]]
        cap = Capture(self.bus, "control", self.cfg, None, lambda _w: None)
        left = [60]

        def step():
            left[0] -= 1
            if self.share.active is not None or left[0] < 0:
                cap.stop()
                return False
            cap.move(dx, dy)
            return True
        GLib.timeout_add(8, step)

    # ---- video of the current browser tab, shown inside the control deck -------
    def viewers(self):
        return [c for c in self.clients() if c.mode == "control" and c.video]

    def sync_watch(self, media=None):
        media = media or self.controls.media()
        want = media["id"][4:] if self.viewers() and media.get("vw") else None
        if want != self.watching:
            if self.watching:
                self.tabs.send(self.watching, "unwatch")
            self.watching = want
        if want and not media.get("live"):
            self.tabs.send(want, "watch")
        read = media["id"][4:] if str(media.get("id", "")).startswith("tab:") and any(
            c.active and c.mode == "control" and c.view == "lyrics" for c in self.clients()) else None
        if read != self.reading:
            if self.reading:
                self.tabs.send(self.reading, "lyrics", False)
            self.reading = read
        if read:
            self.tabs.send(read, "lyrics", True)       # repeated on purpose: pages reload

    def on_tab_frame(self, data, key):
        for c in self.viewers():
            if c.backlog > 12:             # Wi-Fi is behind: skip ahead to the next full frame
                c.need_key = True
                self.tabs.send(self.watching, "key")
            else:
                c.push_frame(data, key)

    def on_caption(self, text, ok):
        for c in self.clients():
            if c.view == "lyrics":
                c.send({"t": "caption", "text": text, "ok": ok})

    def on_tab_art(self, url, data):
        for c in self.clients():
            if c.art_url == url:
                c.send({"t": "art", "data": data})

    # ---- messages from devices -----------------------------------------------
    def on_message(self, c, m):
        t, k, cap = m["t"], self.controls, c.cap
        if t == "dial" and c.direct and m["role"] in ("video", "speaker", "mic"):
            threading.Thread(target=self.direct.dial, args=(c.key, m["role"]), daemon=True).start()
        elif t == "mode" and m["mode"] in (*MODES, "off"):
            self.set_mode(c, m["mode"])
        elif t == "tablet":
            c.panel = m
            self.sync_sliders()
        elif c.mode == "off":
            return
        elif t == "view" and m["view"] in ("video", "art", "lyrics"):
            c.view = m["view"]
            self.push_state()
        elif t == "media":
            k.media_cmd(m["cmd"], m.get("value"))
        elif t == "volume":
            k.set_volume(m["value"])
        elif t == "out":
            self.audio.set_out(str(m["id"]))
        elif t == "mic":
            self.audio.set_mic(str(m["id"]))
        elif t == "brightness":
            k.set_brightness(m["value"])
        elif t == "bt_power":
            self.bt.power(bool(m["on"]))
        elif t == "bt":
            self.headphones(c, str(m["id"]), bool(m["on"]))
        elif t == "ask":
            self.asker = c
            if not self.tabs.ask(str(m["text"])[:8000]):
                self.on_answer("In SideDeck on the laptop, press Add next to Chrome first.", True, True)
        elif t == "app":
            k.launch(m["id"])
        elif t == "action":
            a = m["name"]
            if a == "mute":
                k.toggle_mute()
            elif a == "mic":
                k.toggle_mic()
            elif a == "lock":
                subprocess.Popen(["loginctl", "lock-session"])
            elif cap and a in KEYS:
                cap.keycodes(KEYS[a])
        elif not cap:
            return
        elif t == "touch":
            cap.touch(m["a"], int(m["s"]), float(m["x"]), float(m["y"]))
        elif t == "ptr":
            cap.pointer(float(m["x"]), float(m["y"]))
        elif t == "move":
            cap.move(float(m["x"]), float(m["y"]))
        elif t == "scroll":
            cap.scroll(float(m["x"]), float(m["y"]))
        elif t == "btn" and m["b"] in (0x110, 0x111, 0x112):
            cap.button(m["b"], bool(m["d"]))
        elif t == "text":
            cap.text(str(m["s"])[:500])

    def on_answer(self, text, done, error):
        if getattr(self, "asker", None):
            self.asker.send({"t": "answer", "text": text, "done": done, "error": error})

    def headphones(self, c, address, on):
        """Connect a Bluetooth device to the laptop, taking it from another device first if needed."""
        busy = False
        for o in self.clients() if on else []:
            if any(d["id"] == address and d["connected"] for d in (o.panel.get("bt") or {}).get("devices", [])):
                o.send({"t": "set", "what": "bt_disconnect", "value": address})
                busy = True

        def done(text):
            if text:
                c.send({"t": "notice", "text": text})
            self.controls.poke()
        GLib.timeout_add(1800 if busy else 1, lambda: self.bt.connect(address, on, done) and False)

    def push_state(self):
        linked = [c for c in self.clients() if c.ctl]
        if not linked:
            if self.win and self.win.get_visible():
                self.sync_sliders(self.controls.system())
                self.sync_audio(self.audio.state())
            return
        media, system, bt = self.controls.media(), self.controls.system(), self.bt.state()
        audio = self.audio.state()
        self.sync_audio(audio)
        self.sync_watch(media)
        self.sync_sliders(system)
        art = media.pop("art", "") or ""
        for c in linked:
            w, h = c.cap.size if c.cap else (1920, 1080)
            c.send({"t": "state", "mode": c.mode, "w": w, "h": h, "host": GLib.get_host_name(),
                    "media": media, "system": system, "bt": bt, "audio": audio})
        stale = [c for c in linked if c.art_url != art]
        for c in stale:
            c.art_url = art
        if stale and art.startswith("http"):
            self.tabs.send(media["id"][4:], "art")     # the browser fetches it and answers
        elif stale:
            data = self.controls.art(art)
            for c in stale:
                c.send({"t": "art", "data": data})

    def tick(self):
        self.ticks += 1
        if self.win and self.win.get_visible():
            self.refresh_web()
        if self.ticks % 3 == 0:
            self.push_state()              # keeps the song position honest
        for c in self.clients():
            n, ms = c.stats()
            if n and os.environ.get("SIDEDECK_DEBUG"):
                print(f"{c.name}: {c.mode} fps={n / 2:.0f} delay={ms}ms", flush=True)
            row = self.rows.get(c.key) if self.win else None
            if row and c.active and c.mode != "control":
                row.set_subtitle(f"{n // 2} fps, {ms} ms delay" if n else "Connected")
        return True

    # ---- window ------------------------------------------------------------
    def build(self):
        self.win = Adw.ApplicationWindow(application=self, title="SideDeck", default_width=480,
                                         default_height=700, hide_on_close=True)
        view, header = Adw.ToolbarView(), Adw.HeaderBar()
        stop = Gtk.Button(icon_name="system-shutdown-symbolic", tooltip_text="Disconnect everything and quit")
        stop.connect("clicked", self.quit_all)
        header.pack_end(stop)
        view.add_top_bar(header)
        page = Adw.PreferencesPage()

        self.dev_group = Adw.PreferencesGroup(title="Devices")
        self.find_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Search again", css_classes=["flat"])
        self.find_btn.connect("clicked", self.find)
        self.dev_group.set_header_suffix(self.find_btn)
        self.rows, self.shown, self.dev_sliders = {}, None, {}
        page.add(self.dev_group)

        self.web_group = Adw.PreferencesGroup(
            title="Video, cover and lyrics", description="A small browser add-on sends these to your device. "
            "It can read the pages you open, and talks only to this laptop.")
        self.web_rows, self.web_shown, self.web_notes = [], None, {}
        page.add(self.web_group)

        g = Adw.PreferencesGroup(title="This laptop")
        self.vol = self.slider(g, "Volume", 0, self.controls.set_volume)
        self.bri = self.slider(g, "Brightness", 5, self.controls.set_brightness)
        self.picks = {}
        for kind, title, act in (("outs", "Sound plays on", self.audio.set_out), ("mics", "Microphone", self.audio.set_mic)):
            row = Adw.ComboRow(title=title)
            row.connect("notify::selected", self.picked_audio, kind, act)
            g.add(row)
            self.picks[kind] = [row, None]
        page.add(g)

        g = Adw.PreferencesGroup(title="Extra monitor")
        for key, title, labels, values in (
                ("position", "Placed", ["Right of laptop", "Left of laptop", "Above", "Below"], POSITIONS),
                ("scale", "Size of text", ["100%", "125%", "150%", "200%"], SCALES),
                ("quality", "Picture", ["Sharp", "Balanced", "Light, for weak Wi-Fi"], QUALITY)):
            row = Adw.ComboRow(title=title, model=Gtk.StringList.new(labels))
            row.set_selected(values.index(self.cfg[key]) if self.cfg[key] in values else 0)
            row.connect("notify::selected", self.changed, key, values)
            g.add(row)
        page.add(g)

        g = Adw.PreferencesGroup(title="Mouse and keyboard")
        row = Adw.SwitchRow(title="Use them on my devices too", active=self.cfg["share"],
                            subtitle="Push the pointer past the screen edge, or press Ctrl+Alt+S")
        row.connect("notify::active", self.toggled_share)
        g.add(row)
        self.pair_row = Adw.ActionRow(title="FydeOS and other Bluetooth devices")
        b = Gtk.Button(label="Pair", valign=Gtk.Align.CENTER)
        b.connect("clicked", self.pair)
        self.pair_row.add_suffix(b)
        g.add(self.pair_row)
        page.add(g)

        g = Adw.PreferencesGroup()
        auto = Adw.SwitchRow(title="Start with laptop", subtitle="Lets you connect from your devices any time",
                             active=os.path.exists(AUTOSTART))
        auto.connect("notify::active", self.autostart)
        g.add(auto)
        page.add(g)
        view.set_content(page)
        self.win.set_content(view)
        self.sync_sliders(self.controls.system())
        self.sync_audio(self.audio.state())
        self.refresh()
        self.find()

    @staticmethod
    def slider(parent, title, low, act):
        row = Adw.ActionRow(title=title)
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, 100, 1)
        sc.set_size_request(230, -1)
        sc.set_valign(Gtk.Align.CENTER)
        sc.connect("change-value", lambda _s, _t, v: act(max(low, min(100, int(v)))) and False)
        row.add_suffix(sc)
        (parent.add_row if isinstance(parent, Adw.ExpanderRow) else parent.add)(row)
        return sc

    def sync_audio(self, audio):
        for kind, pick in (self.picks if self.win else {}).items():
            if pick[1] != audio[kind]:
                row, pick[1] = pick[0], None       # None: ignore the changes made here
                row.set_model(Gtk.StringList.new([d["name"] for d in audio[kind]]))
                row.set_selected(next((i for i, d in enumerate(audio[kind]) if d["on"]), Gtk.INVALID_LIST_POSITION))
                pick[1] = audio[kind]

    def picked_audio(self, row, _p, kind, act):
        items, n = self.picks[kind][1], row.get_selected()
        if items and n < len(items) and not items[n]["on"]:
            GLib.idle_add(lambda: act(items[n]["id"]) and False)

    def sync_sliders(self, system=None):
        if not self.win or not self.win.get_visible():
            return
        if system:
            self.vol.set_value(max(0, system["volume"]))
            self.bri.set_value(system["brightness"])
        for (key, what), sc in self.dev_sliders.items():
            sc.set_value(self.server.clients[key].panel.get(what, 0))

    def changed(self, row, _p, key, values):
        self.cfg[key] = values[row.get_selected()]
        self.save()
        for c in self.clients():
            if key == "quality" and c.mode in ("extend", "duplicate"):
                self.set_mode(c, c.mode, True)
            elif key != "quality" and c.mode == "extend" and c.cap:
                c.cap.place()
        self.sync_sharing()

    def toggled_share(self, row, _p):
        self.cfg["share"] = row.get_active()
        self.save()
        self.shortcut(row.get_active())
        self.start_sharing()

    def pair(self, _b):
        if not self.cfg["share"]:
            self.cfg["share"] = True
            self.save()
            self.shortcut(True)
            self.start_sharing()
        if self.bt_hid:
            self.bt_hid.pair()
            self.pairing = True
            self.refresh()

            def end():
                self.pairing = False
                self.refresh()
                return False
            GLib.timeout_add_seconds(120, end)

    @staticmethod
    def shortcut(on):
        """Ctrl+Alt+S as a normal GNOME custom shortcut (visible in Settings, Keyboard)."""
        base = "org.gnome.settings-daemon.plugins.media-keys"
        path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/sidedeck/"
        keys = Gio.Settings.new(base)
        paths = [p for p in keys.get_strv("custom-keybindings") if p != path]
        if on:
            k = Gio.Settings.new_with_path(base + ".custom-keybinding", path)
            k.set_string("name", "SideDeck: switch mouse and keyboard")
            k.set_string("command", f'/usr/bin/python3 "{os.path.abspath(__file__)}" --switch')
            k.set_string("binding", "<Control><Alt>s")
            paths.append(path)
        keys.set_strv("custom-keybindings", paths)

    def autostart(self, row, _p):
        if row.get_active():
            os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
            with open(AUTOSTART, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=SideDeck\n"
                        f'Exec=/usr/bin/python3 "{os.path.abspath(__file__)}" --background\n')
        elif os.path.exists(AUTOSTART):
            os.remove(AUTOSTART)

    def find(self, *_):
        self.find_btn.set_sensitive(False)

        def done(r):
            found, (self.reachable, self.waiting) = r
            self.bg(self.direct.discover, self.set_near)
            known = {d.get("wifi") for d in self.devices.saved.values()} | {d.get("ip") for d in self.devices.saved.values()}
            self.new = {ip: mac for ip, mac in found.items() if ip not in known}
            self.find_btn.set_sensitive(True)
            self.refresh()
        self.bg(lambda: (scan(), self.devices.online()), done)

    def wireless(self, key):
        self.notes[key] = "Switching to Wi-Fi…"
        self.refresh()

        def done(err):
            self.notes[key] = err or "Ready on Wi-Fi. You can unplug the cable"
            self.refresh()
        self.bg(lambda: self.devices.go_wireless(key), done)

    def add_extension(self, name):
        self.web_notes[name] = "Adding…"
        self.refresh_web()

        def done(err):
            self.web_notes[name] = err or f"Added. Close {name} completely and open it again"
            self.refresh_web()
        self.bg(lambda: browsers.add(name), done)

    def refresh_web(self):
        live = {b for _n, b in self.tabs.names.values()}
        items = [(name, "Working" if ident in live else self.web_notes.get(name) or (
            f"Added. Close {name} completely and open it again" if there else "Not added yet"),
            ident not in live and not there) for name, ident, there in browsers.found()]
        if items == self.web_shown:
            return
        self.web_shown = items
        for r in self.web_rows:
            self.web_group.remove(r)
        self.web_rows = []
        for name, sub, can_add in items:
            row = Adw.ActionRow(title=name, subtitle=sub)
            if can_add:
                b = Gtk.Button(label="Add", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
                b.connect("clicked", lambda _b, n=name: self.add_extension(n))
                row.add_suffix(b)
            self.web_group.add(row)
            self.web_rows.append(row)
        self.web_group.set_visible(bool(items))

    def refresh(self):
        """Redraw the device list, only when something in it changed."""
        for k, n in self.notes.items():
            print(f"{k}: {n}", flush=True)
        if not self.win:
            return
        self.refresh_web()
        ok = self.bt_hid and self.bt_hid.ok
        self.pair_row.set_subtitle(
            "Connected" if ok else "Now open Bluetooth on the device and choose SideDeck (or this laptop's name)"
            if getattr(self, "pairing", False) else "Paired. It connects when the device is near" if self.cfg["paired"]
            else "Pair once, then this mouse and keyboard work everywhere on it")
        items = []
        for key in [*self.devices.saved, *(k for k in self.reachable if k not in self.devices.saved)]:
            c = self.server.clients.get(key)
            on = bool(c and c.active)
            items.append((key, self.devices.saved.get(key, {}).get("name") or "New device",
                          self.notes.get(key) or ("Connected" if on else
                          "Available" if key in self.reachable or (c and c.ctl) else
                          ALLOW if self.devices.saved.get(key, {}).get("wifi", "-") + ":5555" in self.waiting else
                          OPEN_APP if self.devices.saved.get(key, {}).get("pin") else "Not reachable"),
                          c.mode if on else "", not {":", "."} & set(self.reachable.get(key, ":")),
                          "volume" in c.panel if on else False))
        items += [("near" + n["ip"], n["name"], self.notes.get("near" + n["ip"]) or "Ready to pair", "", False, n["ip"])
                  for n in self.near if n["key"] not in self.devices.saved]
        items += [(ip, "New device on Wi-Fi", self.notes.get(ip) or ip, "", False, None) for ip in self.new]
        items += [(s, "New USB device", "Unlock it and press Allow on its screen", "", False, None) for s in self.waiting if ":" not in s]
        items += [("pair" + k, "Phone ready to pair", self.notes.get("pair" + k) or "Type the 6-digit code from its screen",
                   "", False, k) for k in self.pairable]
        if items == self.shown and self.rows:
            return
        self.shown = items
        for r in self.rows.values():
            self.dev_group.remove(r)
        self.rows, self.dev_sliders = {}, {}
        for key, name, sub, mode, usb, extra in items:
            row = self.rows[key] = (Adw.ExpanderRow(title=name, subtitle=sub, expanded=True) if mode
                                    else Adw.ActionRow(title=name, subtitle=sub))
            if usb and key in self.devices.saved and not self.devices.saved[key].get("wifi"):
                b = Gtk.Button(label="Use Wi-Fi", valign=Gtk.Align.CENTER, tooltip_text="So you can unplug the cable")
                b.connect("clicked", lambda _b, k=key: self.wireless(k))
                row.add_suffix(b)
            if key.startswith("pair") and extra in self.pairable:
                entry = Gtk.Entry(text=self.code, placeholder_text="Code", max_length=8, width_chars=7, valign=Gtk.Align.CENTER,
                                  input_purpose=Gtk.InputPurpose.DIGITS)
                entry.connect("changed", lambda e: setattr(self, "code", e.get_text()))
                entry.connect("activate", lambda _e, k=extra: self.pair_phone(k))
                b = Gtk.Button(label="Pair", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
                b.connect("clicked", lambda _b, k=extra: self.pair_phone(k))
                row.add_suffix(entry)
                row.add_suffix(b)
            elif key not in self.waiting:
                b = Gtk.Button(label="Disconnect" if mode else "Connect", valign=Gtk.Align.CENTER)
                if key.startswith("near"):
                    b.connect("clicked", lambda _b, i=extra, k=key: self.pair_direct(i, k))
                elif mode:
                    b.connect("clicked", lambda _b, k=key: self.set_mode(self.server.clients[k], "off"))
                else:
                    b.connect("clicked", lambda _b, k=key: self.start(k, ip=k if k in self.new else None))
                row.add_suffix(b)
            if mode:
                pick = Adw.ComboRow(title="Use as", model=Gtk.StringList.new(MODE_NAMES), selected=MODES.index(mode))
                pick.connect("notify::selected", lambda r, _p, k=key: self.start(k, MODES[r.get_selected()]))
                row.add_row(pick)
                for what, label, low in (("volume", "Volume", 0), ("brightness", "Brightness", 5)):
                    if what == "volume" and not extra:
                        continue
                    self.dev_sliders[key, what] = self.slider(row, label, low, lambda v, k=key, w=what:
                        self.server.clients[k].send({"t": "set", "what": w, "value": v}))
            self.dev_group.add(row)
        if not items:
            row = self.rows[""] = Adw.ActionRow(title="No devices yet", subtitle="Install and open SideDeck on your "
                                                "phone or tablet, on the same Wi-Fi. It appears here by itself")
            self.dev_group.add(row)
        self.sync_sliders()


if __name__ == "__main__":
    GLib.set_application_name("SideDeck")
    code = App().run(sys.argv)
    sys.stdout.flush()
    os._exit(code)                         # everything is closed; do not wait for socket threads
