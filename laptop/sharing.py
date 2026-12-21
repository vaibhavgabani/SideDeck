"""One mouse and keyboard for the laptop and its devices.

GNOME hands over the pointer and keyboard when the pointer is pushed through a screen edge that has a device
behind it (the same mechanism Input Leap and Lan Mouse use), and everything typed or moved goes there until it
is pushed back.
"""
import ctypes
import ctypes.util

from gi.repository import Gio, GLib

from hid import Keyboard

IC = "org.gnome.Mutter.InputCapture"
SEAT_ADDED, FRAME, MOTION, BUTTON, SCROLL, SCROLL_STEP, KEY = 3, 100, 300, 500, 600, 603, 700
CAPS = [1 << 0, 1 << 2, 1 << 4, 1 << 5]    # pointer, keyboard, scroll, button
CTRL, ALT, S = (29, 97), (56, 100), 31
OPPOSITE = {"left": "right", "right": "left", "above": "below", "below": "above"}
PUSH = 180                                 # how far past the edge the pointer is pushed before it comes back
SPAN = {"left": 1900, "right": 1900, "above": 1060, "below": 1060}


def _libei():
    lib = ctypes.CDLL(ctypes.util.find_library("ei") or "libei.so.1")
    p, i, d = ctypes.c_void_p, ctypes.c_int, ctypes.c_double
    for name, res, args in (("new_receiver", p, [p]), ("configure_name", None, [p, ctypes.c_char_p]),
                            ("setup_backend_fd", i, [p, i]), ("get_fd", i, [p]), ("dispatch", None, [p]),
                            ("get_event", p, [p]), ("event_unref", p, [p]), ("event_get_type", i, [p]),
                            ("event_get_seat", p, [p]), ("event_pointer_get_dx", d, [p]),
                            ("event_pointer_get_dy", d, [p]), ("event_button_get_button", ctypes.c_uint32, [p]),
                            ("event_button_get_is_press", ctypes.c_bool, [p]), ("event_scroll_get_dx", d, [p]),
                            ("event_scroll_get_dy", d, [p]), ("event_scroll_get_discrete_dx", ctypes.c_int32, [p]),
                            ("event_scroll_get_discrete_dy", ctypes.c_int32, [p]),
                            ("event_keyboard_get_key", ctypes.c_uint32, [p]),
                            ("event_keyboard_get_key_is_press", ctypes.c_bool, [p]), ("unref", p, [p])):
        f = getattr(lib, "ei_" + name)
        f.restype, f.argtypes = res, args
    return lib


class Sharing:
    def __init__(self, bus, changed):
        self.bus, self.changed = bus, changed
        self.lib = _libei()
        self.targets = []                  # [(edge, HID)] in order
        self.barriers = {}                 # barrier id -> index into targets
        self.active = None                 # index of the device being controlled
        self.session = self.ei = None
        self.held = set()
        self.subs, self.watch = [], 0

    def _call(self, method, sig=None, args=None):
        return self.bus.call_sync(IC, self.session, IC + ".Session", method,
                                  GLib.Variant(sig, args) if sig else None, None, 0, 3000, None).unpack()

    def set_targets(self, targets):
        """targets: [(edge, hid)]"""
        if [(e, id(h)) for e, h in targets] == [(e, id(h)) for e, h in self.targets]:
            return
        self.back()
        self.targets = targets
        if targets and not self.session:
            self._open()
        if self.session:
            self._arm()

    def _open(self):
        self.session = self.bus.call_sync(IC, "/org/gnome/Mutter/InputCapture", IC, "CreateSession",
                                          GLib.Variant("(u)", (3,)), None, 0, 3000, None).unpack()[0]
        for sig, fn in (("Activated", self._activated), ("Deactivated", self._deactivated),
                        ("ZonesChanged", self._arm), ("Closed", self._closed)):
            self.subs.append(self.bus.signal_subscribe(IC, IC + ".Session", sig, self.session, None, 0,
                                                       lambda _c, _s, _p, _i, _n, a, f=fn: f(*a.unpack())))
        res, fds = self.bus.call_with_unix_fd_list_sync(IC, self.session, IC + ".Session", "ConnectToEIS", None,
                                                        None, 0, 3000, None, None)
        self.ei = self.lib.ei_new_receiver(None)
        self.lib.ei_configure_name(self.ei, b"SideDeck")
        self.lib.ei_setup_backend_fd(self.ei, fds.get(res.unpack()[0]))
        self.channel = GLib.IOChannel.unix_new(self.lib.ei_get_fd(self.ei))
        self.watch = GLib.io_add_watch(self.channel, GLib.PRIORITY_HIGH, GLib.IOCondition.IN, self._events)

    def _arm(self):
        """Put a barrier on the outer edge of the screens for each device."""
        self._call("ClearBarriers")
        self.barriers = {}
        serial, zones = self._call("GetZones")
        for n, (edge, _hid) in enumerate(self.targets):
            for w, h, x, y in zones:
                line = {"left": (x, y, x, y + h), "right": (x + w, y, x + w, y + h),
                        "above": (x, y, x + w, y), "below": (x, y + h, x + w, y + h)}[edge]
                try:
                    self.barriers[self._call("AddBarrier", "(u(iiii))", (serial, line))[0]] = n
                except GLib.Error:
                    pass                   # another screen sits on that side of this one
        self._call("Enable" if self.barriers else "Disable")

    # ---- crossing over ---------------------------------------------------------
    def _activated(self, barrier, _activation, at):
        n = self.barriers.get(barrier)
        if n is None or not self.targets[n][1].ok:
            return self._release(at)
        self.active, self.at, self.held = n, at, set()
        edge, hid = self.targets[n]
        self.kb = Keyboard(hid.send, hid.pace)
        self.depth = self.beyond = 0.0
        slam = {"right": (-1, 0), "left": (1, 0), "above": (0, 1), "below": (0, -1)}[edge]
        self.kb.move(slam[0] * 6000, slam[1] * 6000)    # start at the matching edge over there
        self.kb._mouse()
        self.changed()

    def _track(self, dx, dy):
        """Relative motion only, so estimate how deep the pointer is and notice when it is pushed back out."""
        edge = self.targets[self.active][0]
        inward = {"right": dx, "left": -dx, "above": -dy, "below": dy}[edge]
        self.depth += inward
        if self.depth < 0:
            self.beyond -= self.depth
            self.depth = 0
            if self.beyond > PUSH:
                self.back()
        elif inward > 0:
            self.beyond = 0
        self.depth = min(self.depth, SPAN[edge])

    def back(self):
        if self.active is not None:
            self.kb.let_go()
            edge, at = self.targets[self.active][0], self.at
            step = {"right": (-12, 0), "left": (12, 0), "above": (0, 12), "below": (0, -12)}[edge]
            self.active = None
            self._release((at[0] + step[0], at[1] + step[1]))
            self.changed()

    def _release(self, at):
        self._call("Release", "(a{sv})", ({"cursor_position": GLib.Variant("(dd)", at)},))

    def _deactivated(self, _activation):
        if self.active is not None:
            self.kb.let_go()
            self.active = None
            self.changed()

    # ---- events from GNOME -------------------------------------------------------
    def _events(self, *_):
        L = self.lib
        L.ei_dispatch(self.ei)
        while e := L.ei_get_event(self.ei):
            t = L.ei_event_get_type(e)
            if t == SEAT_ADDED:
                L.ei_seat_bind_capabilities.argtypes = [ctypes.c_void_p]
                L.ei_seat_bind_capabilities(ctypes.c_void_p(L.ei_event_get_seat(e)), *map(ctypes.c_int, CAPS), None)
            elif self.active is not None:
                if t == MOTION:
                    dx, dy = L.ei_event_pointer_get_dx(e), L.ei_event_pointer_get_dy(e)
                    self.kb.move(dx, dy)
                    self._track(dx, dy)
                elif t == BUTTON:
                    self.kb.button(L.ei_event_button_get_button(e), L.ei_event_button_get_is_press(e))
                elif t == SCROLL_STEP:
                    self.kb.scroll(L.ei_event_scroll_get_discrete_dx(e) / 120, -L.ei_event_scroll_get_discrete_dy(e) / 120)
                elif t == SCROLL:
                    self.kb.scroll(L.ei_event_scroll_get_dx(e) / 15, -L.ei_event_scroll_get_dy(e) / 15)
                elif t == KEY:
                    self._key(L.ei_event_keyboard_get_key(e), L.ei_event_keyboard_get_key_is_press(e))
            L.ei_event_unref(e)
        return True

    def _key(self, code, down):
        (self.held.add if down else self.held.discard)(code)
        if down and code == S and self.held & set(CTRL) and self.held & set(ALT):
            return self.back()
        self.kb.key(code, down)

    def _closed(self):
        self.session = None
        self.close()

    def close(self):
        if self.session:
            self.back()
        for s in self.subs:
            self.bus.signal_unsubscribe(s)
        self.subs = []
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.ei:
            self.lib.ei_unref(self.ei)
            self.ei = None
        if self.session:
            self._call("Close")
            self.session = None
        self.targets, self.barriers = [], {}
