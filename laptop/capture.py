"""GNOME virtual monitor / mirror capture, H.264 encoding and input injection."""
import threading

import gi
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

from h264 import no_reorder

Gst.init(None)

RD = "org.gnome.Mutter.RemoteDesktop"
SC = "org.gnome.Mutter.ScreenCast"
DC = "org.gnome.Mutter.DisplayConfig"
PROPS = "org.freedesktop.DBus.Properties"
MAX_IN_FLIGHT = 4          # frames sent but not yet received by the device
QP = {"sharp": 20, "balanced": 25, "light": 32}


class Capture:
    """One GNOME session. kind: 'extend', 'duplicate' or 'control' (input only)."""

    def __init__(self, bus, kind, cfg, on_frame, on_closed):
        self.monitor, self.before = None, monitors(bus) if kind == "extend" else set()
        self.bus, self.kind, self.cfg = bus, kind, cfg
        self.on_frame, self.on_closed = on_frame, on_closed
        self.size = (1920, 1080)
        self.stream = self.pipe = self.node = None
        self.cond = threading.Condition()
        self.in_flight = 0
        self.client = self.stopped = False
        self.subs = []

        self.rd = self._call(RD, "/org/gnome/Mutter/RemoteDesktop", RD, "CreateSession")[0]
        self.subs.append(bus.signal_subscribe(RD, RD + ".Session", "Closed", self.rd, None, 0,
                                              lambda *_: self._closed()))
        if kind != "control":
            sid = self._call(RD, self.rd, PROPS, "Get", "(ss)", (RD + ".Session", "SessionId"))[0]
            sc = self._call(SC, "/org/gnome/Mutter/ScreenCast", SC, "CreateSession", "(a{sv})",
                            ({"remote-desktop-session-id": GLib.Variant("s", sid)},))[0]
            opts = {"cursor-mode": GLib.Variant("u", 1)}
            if kind == "extend":
                opts["is-platform"] = GLib.Variant("b", True)
                self.stream = self._call(SC, sc, SC + ".Session", "RecordVirtual", "(a{sv})", (opts,))[0]
            else:
                name, self.size = primary_monitor(bus)
                self.stream = self._call(SC, sc, SC + ".Session", "RecordMonitor", "(sa{sv})", (name, opts))[0]
            self.subs.append(bus.signal_subscribe(SC, SC + ".Stream", "PipeWireStreamAdded",
                                                  self.stream, None, 0, self._on_node))
        self._call(RD, self.rd, RD + ".Session", "Start")

    def _call(self, dest, path, iface, method, sig=None, args=None):
        params = GLib.Variant(sig, args) if sig else None
        return self.bus.call_sync(dest, path, iface, method, params, None, 0, 5000, None).unpack()

    def _closed(self):
        if not self.stopped:
            self.stop(False)
            self.on_closed("GNOME ended the screen session")

    # ---- video -------------------------------------------------------------
    def _on_node(self, _c, _s, _p, _i, _n, args):
        self.node = args.unpack()[0]
        w, h = self.size
        caps = f"video/x-raw,width={w},height={h},max-framerate=60/1" if self.kind == "extend" else "video/x-raw"
        qp = QP.get(self.cfg.get("quality"), 25)
        if Gst.ElementFactory.find("vaapih264enc"):
            enc = (f"vaapipostproc ! vaapih264enc name=enc rate-control=cqp init-qp={qp} max-bframes=0 "
                   "keyframe-period=600 quality-level=7")
        else:
            enc = ("videoconvert ! video/x-raw,format=I420 ! x264enc name=enc tune=zerolatency "
                   f"speed-preset=ultrafast pass=quant quantizer={qp} key-int-max=600")
        self.pipe = Gst.parse_launch(
            f"pipewiresrc path={self.node} do-timestamp=true keepalive-time=500 ! {caps} ! "
            "queue name=q leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 ! "
            f"{enc} ! video/x-h264,stream-format=byte-stream,alignment=au ! "
            "appsink name=out emit-signals=true sync=false max-buffers=8")
        self.pipe.get_by_name("q").get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, self._gate)
        self.pipe.get_by_name("out").connect("new-sample", self._sample)
        bus = self.pipe.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self._error)
        self.pipe.set_state(Gst.State.PLAYING)
        if self.kind == "extend":
            GLib.timeout_add(700, self.place)

    def _gate(self, _pad, _info):
        """Hold the newest raw frame until the device has caught up, so lag never builds."""
        with self.cond:
            while not self.stopped and (not self.client or self.in_flight >= MAX_IN_FLIGHT):
                self.cond.wait(1)
            self.in_flight += 1
        return Gst.PadProbeReturn.OK

    def _sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample and not self.stopped:
            buf = sample.get_buffer()
            key = not buf.has_flags(Gst.BufferFlags.DELTA_UNIT)
            data = buf.extract_dup(0, buf.get_size())
            self.on_frame(no_reorder(data) if key else data, key)
        return Gst.FlowReturn.OK

    def _error(self, _b, msg):
        err, _dbg = msg.parse_error()
        if not self.stopped:
            self.stop()
            self.on_closed(f"Video error: {err.message}")

    def frame_done(self):
        with self.cond:
            self.in_flight = max(0, self.in_flight - 1)
            self.cond.notify()

    def set_client(self, present):
        with self.cond:
            self.client, self.in_flight = present, 0
            self.cond.notify()
        if present and self.pipe:
            key = Gst.Structure.new_from_string("GstForceKeyUnit, all-headers=(boolean)true, count=(uint)0")
            self.pipe.get_by_name("out").get_static_pad("sink").push_event(
                Gst.Event.new_custom(Gst.EventType.CUSTOM_UPSTREAM, key))

    # ---- monitor placement -------------------------------------------------
    def place(self):
        if not self.stopped:
            try:
                self.monitor = self.monitor or next(iter(monitors(self.bus) - self.before), None)
                if self.monitor:
                    place_virtual(self.bus, self.monitor, self.cfg["position"], float(self.cfg["scale"]))
            except GLib.Error as e:
                print("Could not place monitor:", e.message)
        return False

    # ---- input -------------------------------------------------------------
    def notify(self, method, sig, *args):
        if not self.stopped:
            self.bus.call(RD, self.rd, RD + ".Session", method, GLib.Variant(sig, args), None, 0, 1000, None, None)

    def touch(self, action, slot, x, y):
        if action == "up":
            self.notify("NotifyTouchUp", "(u)", slot)
        elif self.stream:
            self.notify("NotifyTouchDown" if action == "down" else "NotifyTouchMotion", "(sudd)",
                        self.stream, slot, x * self.size[0], y * self.size[1])

    def pointer(self, x, y):
        if self.stream:
            self.notify("NotifyPointerMotionAbsolute", "(sdd)", self.stream, x * self.size[0], y * self.size[1])

    def move(self, dx, dy):
        self.notify("NotifyPointerMotionRelative", "(dd)", dx, dy)

    def button(self, code, down):
        self.notify("NotifyPointerButton", "(ib)", code, down)

    def scroll(self, dx, dy):
        self.notify("NotifyPointerAxis", "(ddu)", dx, dy, 0)

    def keycodes(self, codes):
        for c in codes:
            self.notify("NotifyKeyboardKeycode", "(ub)", c, True)
        for c in reversed(codes):
            self.notify("NotifyKeyboardKeycode", "(ub)", c, False)

    def text(self, s):
        for ch in s:
            cp = ord(ch)
            sym = {"\n": 0xFF0D, "\b": 0xFF08, "\t": 0xFF09, "\x1b": 0xFF1B}.get(
                ch, cp if 0x20 <= cp <= 0xFF else 0x01000000 + cp)
            self.notify("NotifyKeyboardKeysym", "(ub)", sym, True)
            self.notify("NotifyKeyboardKeysym", "(ub)", sym, False)

    def stop(self, close=True):
        if self.stopped:
            return
        with self.cond:
            self.stopped = True
            self.cond.notify_all()
        for s in self.subs:
            self.bus.signal_unsubscribe(s)
        if self.pipe:
            self.pipe.get_bus().remove_signal_watch()
            self.pipe.set_state(Gst.State.NULL)
        if close:
            try:
                self._call(RD, self.rd, RD + ".Session", "Stop")
            except GLib.Error:
                pass


def _state(bus):
    return bus.call_sync(DC, "/org/gnome/Mutter/DisplayConfig", DC, "GetCurrentState",
                         None, None, 0, 5000, None).unpack()


def _current_mode(mon):
    return next((m for m in mon[1] if m[6].get("is-current")), None)


def primary_monitor(bus):
    _serial, mons, logical, _p = _state(bus)
    name = next((l[5][0][0] for l in logical if l[4]), logical[0][5][0][0])
    mode = next(_current_mode(m) for m in mons if m[0][0] == name)
    return name, (mode[1], mode[2])


def monitors(bus):
    return {m[0][0] for m in _state(bus)[1]}


def place_virtual(bus, virt, position, scale):
    """Put one virtual monitor next to all the others."""
    serial, mons, logical, _p = _state(bus)
    by_name = {m[0][0]: m for m in mons}
    if virt not in by_name:
        return
    mode = _current_mode(by_name[virt])
    scale = min(mode[5], key=lambda s: abs(s - scale))
    vw, vh = round(mode[1] / scale), round(mode[2] / scale)
    real = []
    for x, y, s, t, prim, lm, _ in logical:
        if lm[0][0] == virt:
            continue
        m = _current_mode(by_name[lm[0][0]])
        w, h = (m[2], m[1]) if t % 2 else (m[1], m[2])
        real.append([x, y, s, t, prim, lm, round(w / s), round(h / s)])
    p = next((r for r in real if r[4]), real[0])
    left, right = min(r[0] for r in real), max(r[0] + r[6] for r in real)
    top, bottom = min(r[1] for r in real), max(r[1] + r[7] for r in real)
    vx, vy = {"left": (left - vw, p[1]), "above": (p[0], top - vh),
              "below": (p[0], bottom)}.get(position, (right, p[1]))
    ox, oy = min(left, vx), min(top, vy)
    out = [(r[0] - ox, r[1] - oy, r[2], r[3], r[4],
            [(m[0], _current_mode(by_name[m[0]])[0], {}) for m in r[5]]) for r in real]
    out.append((vx - ox, vy - oy, scale, 0, False, [(virt, mode[0], {})]))
    bus.call_sync(DC, "/org/gnome/Mutter/DisplayConfig", DC, "ApplyMonitorsConfig",
                  GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, out, {})), None, 0, 5000, None)
