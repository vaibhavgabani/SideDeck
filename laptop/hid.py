"""A keyboard and mouse as other devices see them: report layout, key codes and the two ways to deliver them."""
import struct
import subprocess
import time

from gi.repository import Gio, GLib

# Report 1: keyboard (modifiers, reserved, 6 keys). Report 2: mouse (buttons, x16, y16, wheel, sideways wheel).
REPORT_MAP = bytes.fromhex(
    "05010906a1018501050719e029e71500250175019508810295017508810195067508150026ff000507190029ff8100"
    "0508190129057501950591029501750391 01c0".replace(" ", "") +
    "05010902a10185020901a1000509190129051500250195057501810295017503810105010930093116018026ff7f"
    "75109502810609381581257f750895018106050c0a38021581257f750895018106c0c0")

_ROWS = {30: 4, 48: 5, 46: 6, 32: 7, 18: 8, 33: 9, 34: 10, 35: 11, 23: 12, 36: 13, 37: 14, 38: 15, 50: 16, 49: 17,
         24: 18, 25: 19, 16: 20, 19: 21, 31: 22, 20: 23, 22: 24, 47: 25, 17: 26, 45: 27, 21: 28, 44: 29,
         28: 40, 1: 41, 14: 42, 15: 43, 57: 44, 12: 45, 13: 46, 26: 47, 27: 48, 43: 49, 39: 51, 40: 52, 41: 53,
         51: 54, 52: 55, 53: 56, 58: 57, 87: 68, 88: 69, 99: 70, 70: 71, 119: 72, 110: 73, 102: 74, 104: 75,
         111: 76, 107: 77, 109: 78, 106: 79, 105: 80, 108: 81, 103: 82, 69: 83, 98: 84, 55: 85, 74: 86, 78: 87,
         96: 88, 79: 89, 80: 90, 81: 91, 75: 92, 76: 93, 77: 94, 71: 95, 72: 96, 73: 97, 82: 98, 83: 99, 86: 100,
         127: 101}
KEYCODES = {**_ROWS, **{2 + i: 30 + i for i in range(10)}, **{59 + i: 58 + i for i in range(10)}}
MODIFIERS = {29: 1, 42: 2, 56: 4, 125: 8, 97: 16, 54: 32, 100: 64, 126: 128}
BUTTONS = {0x110: 1, 0x111: 2, 0x112: 4, 0x113: 8, 0x114: 16}


class Keyboard:
    """Turns single key and button events into reports, and sends motion at a steady pace."""

    def __init__(self, send, pace_ms):
        self.send, self.pace = send, pace_ms
        self.mods, self.keys, self.buttons = 0, [], 0
        self.x = self.y = self.wx = self.wy = 0.0
        self.timer = 0

    def key(self, code, down):
        if code in MODIFIERS:
            self.mods = self.mods | MODIFIERS[code] if down else self.mods & ~MODIFIERS[code]
        elif code in KEYCODES:
            k = KEYCODES[code]
            self.keys = [x for x in self.keys if x != k] + ([k] if down else [])
        else:
            return
        self.send(1, bytes([self.mods, 0, *(self.keys[-6:] + [0] * 6)[:6]]))

    def button(self, code, down):
        b = BUTTONS.get(code, 0)
        self.buttons = self.buttons | b if down else self.buttons & ~b
        self._mouse()

    def move(self, dx, dy):
        self.x += dx
        self.y += dy
        self._later()

    def scroll(self, dx, dy):
        self.wx += dx
        self.wy += dy
        self._later()

    def _later(self):
        if not self.timer:
            self.timer = GLib.timeout_add(self.pace, self._mouse, priority=GLib.PRIORITY_HIGH)

    def _mouse(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        x, y, wx, wy = (max(-lim, min(lim, int(v))) for v, lim in
                        ((self.x, 32767), (self.y, 32767), (self.wx, 127), (self.wy, 127)))
        self.x, self.y, self.wx, self.wy = self.x - x, self.y - y, self.wx - wx, self.wy - wy
        self.send(2, struct.pack("<Bhhbb", self.buttons, x, y, wy, wx))
        return False

    def let_go(self):
        self.mods, self.keys, self.buttons = 0, [], 0
        self.x = self.y = self.wx = self.wy = 0.0
        self.send(1, bytes(8))
        self._mouse()


class AdbHid:
    """A virtual USB keyboard and mouse on an Android device, created by a small helper run through ADB."""

    pace = 8

    def __init__(self, adb, serial, pkg):
        path = subprocess.run([adb, "-s", serial, "shell", "pm", "path", pkg], capture_output=True, text=True,
                              timeout=8).stdout.strip().split("\n")[0].replace("package:", "")
        self.p = subprocess.Popen([adb, "-s", serial, "shell", "-T", f"CLASSPATH={path} app_process / {pkg}.Hid"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
        self.p.stdin.write(struct.pack(">H", len(REPORT_MAP)) + REPORT_MAP)
        self.ok = self.p.stdout.readline().strip() == b"ready"
        if not self.ok:
            self.close()

    def send(self, report, data):
        try:
            self.p.stdin.write(struct.pack(">H", len(data) + 1) + bytes([report]) + data)
        except OSError:
            self.ok = False

    def close(self):
        self.ok = False
        self.p.kill()


BZ, BLE_ROOT = "org.bluez", "/io/github/vaibhavgabani/sidedeck"
_XML = """<node>
<interface name='org.freedesktop.DBus.ObjectManager'><method name='GetManagedObjects'><arg type='a{oa{sa{sv}}}' direction='out'/></method></interface>
<interface name='org.bluez.GattCharacteristic1'>
 <method name='ReadValue'><arg type='a{sv}' direction='in'/><arg type='ay' direction='out'/></method>
 <method name='WriteValue'><arg type='ay' direction='in'/><arg type='a{sv}' direction='in'/></method>
 <method name='StartNotify'/><method name='StopNotify'/></interface>
<interface name='org.bluez.GattDescriptor1'><method name='ReadValue'><arg type='a{sv}' direction='in'/><arg type='ay' direction='out'/></method></interface>
<interface name='org.bluez.LEAdvertisement1'><method name='Release'/>
 <property name='Type' type='s' access='read'/><property name='ServiceUUIDs' type='as' access='read'/>
 <property name='LocalName' type='s' access='read'/><property name='Appearance' type='q' access='read'/>
 <property name='Discoverable' type='b' access='read'/></interface>
<interface name='org.bluez.Agent1'><method name='Release'/><method name='Cancel'/>
 <method name='RequestAuthorization'><arg type='o' direction='in'/></method>
 <method name='AuthorizeService'><arg type='o' direction='in'/><arg type='s' direction='in'/></method>
 <method name='RequestConfirmation'><arg type='o' direction='in'/><arg type='u' direction='in'/></method></interface>
</node>"""


class BluetoothHid:
    """Makes this laptop a Bluetooth keyboard and mouse. Works with any device, no app or ADB needed there."""

    pace = 12
    ADAPTER = "/org/bluez/hci0"

    def __init__(self, changed):
        self.changed = changed
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.listening = set()             # report paths a device has subscribed to
        self.pair_until = 0
        self.up = False
        self.node = Gio.DBusNodeInfo.new_for_xml(_XML)
        self.chars, self.values, self.regs = {}, {}, []
        self._define()
        for path in [BLE_ROOT, *self.objects]:
            for iface in ({"org.freedesktop.DBus.ObjectManager"} if path == BLE_ROOT else self.objects[path]):
                info = self.node.lookup_interface(iface)
                if info:
                    self.regs.append(self.bus.register_object(path, info, self._call, None, None))
        for name in ("adv", "agent"):
            info = self.node.lookup_interface(BZ + (".LEAdvertisement1" if name == "adv" else ".Agent1"))
            self.regs.append(self.bus.register_object(f"{BLE_ROOT}/{name}", info, self._call, self._get, None))

    @property
    def ok(self):
        return len(self.listening) >= 2

    def _define(self):
        """HID over GATT: one HID service with a keyboard and a mouse report, plus device info and battery."""
        self.objects = {}
        v = GLib.Variant

        def service(n, uuid):
            p = f"{BLE_ROOT}/s{n}"
            self.objects[p] = {BZ + ".GattService1": {"UUID": v("s", uuid), "Primary": v("b", True)}}
            return p

        def char(svc, n, uuid, flags, value, ref=None):
            p = f"{svc}/c{n}"
            self.values[p] = value
            self.objects[p] = {BZ + ".GattCharacteristic1": {"UUID": v("s", uuid), "Service": v("o", svc),
                                                             "Flags": v("as", flags)}}
            if ref:
                d = p + "/d0"
                self.values[d] = ref
                self.objects[d] = {BZ + ".GattDescriptor1": {"UUID": v("s", "2908"), "Characteristic": v("o", p),
                                                             "Flags": v("as", ["read"])}}
            return p
        s = service(0, "1812")
        char(s, 0, "2a4a", ["read"], bytes([0x11, 0x01, 0, 0x03]))
        char(s, 1, "2a4b", ["encrypt-read"], REPORT_MAP)
        char(s, 2, "2a4c", ["write-without-response"], b"\0")
        char(s, 3, "2a4e", ["read", "write-without-response"], b"\1")
        self.reports = {1: char(s, 4, "2a4d", ["encrypt-read", "notify"], bytes(8), b"\1\1"),
                        2: char(s, 5, "2a4d", ["encrypt-read", "notify"], bytes(7), b"\2\1")}
        char(s, 6, "2a4d", ["encrypt-read", "encrypt-write", "write-without-response"], b"\0", b"\1\2")
        s = service(1, "180a")
        char(s, 0, "2a50", ["read"], bytes([2, 0x6b, 0x1d, 0x46, 0x02, 0x01, 0x00]))
        s = service(2, "180f")
        char(s, 0, "2a19", ["read", "notify"], bytes([100]))

    def _get(self, _c, _s, path, _i, prop):
        return {"Type": GLib.Variant("s", "peripheral"), "ServiceUUIDs": GLib.Variant("as", ["1812"]),
                "LocalName": GLib.Variant("s", "SideDeck"), "Appearance": GLib.Variant("q", 0x03C0),
                "Discoverable": GLib.Variant("b", True)}[prop]

    def _call(self, _c, _s, path, iface, method, args, inv):
        if method == "GetManagedObjects":
            inv.return_value(GLib.Variant("(a{oa{sa{sv}}})", (self.objects,)))
        elif method == "ReadValue":
            off = args.unpack()[0].get("offset", 0)
            inv.return_value(GLib.Variant("(ay)", (self.values[path][off:],)))
        elif method in ("StartNotify", "StopNotify"):
            if path in self.reports.values():
                (self.listening.add if method == "StartNotify" else self.listening.discard)(path)
                self.changed()
            inv.return_value(None)
        elif iface.endswith("Agent1") and method.startswith(("Request", "Authorize")) and time.monotonic() > self.pair_until:
            inv.return_dbus_error(BZ + ".Error.Rejected", "Not pairing now")
        else:
            inv.return_value(None)

    def _bz(self, path, iface, method, sig=None, args=None, done=None):
        def finish(bus, res):
            try:
                bus.call_finish(res)
                err = ""
            except GLib.Error as e:
                err = e.message
                print("Bluetooth:", method, err, flush=True)
            if done:
                done(err)
        self.bus.call(BZ, path, iface, method, GLib.Variant(sig, args) if sig else None, None, 0, 20000, None, finish)

    def start(self):
        if not self.up:
            self.up = True
            self._bz(self.ADAPTER, BZ + ".GattManager1", "RegisterApplication", "(oa{sv})", (BLE_ROOT, {}))
            self._bz(self.ADAPTER, BZ + ".LEAdvertisingManager1", "RegisterAdvertisement", "(oa{sv})", (BLE_ROOT + "/adv", {}))

    def _pairable(self, on):
        self._bz(self.ADAPTER, "org.freedesktop.DBus.Properties", "Set", "(ssv)",
                 (BZ + ".Adapter1", "Pairable", GLib.Variant("b", on)))

    def pair(self, seconds=120):
        """Accept a new device for a short while only; outside that time nobody can pair."""
        self.start()
        self.pair_until = time.monotonic() + seconds
        agent = BLE_ROOT + "/agent"
        self._bz("/org/bluez", BZ + ".AgentManager1", "RegisterAgent", "(os)", (agent, "NoInputNoOutput"),
                 lambda _e: self._bz("/org/bluez", BZ + ".AgentManager1", "RequestDefaultAgent", "(o)", (agent,)))
        self._pairable(True)

        def end():
            if time.monotonic() >= self.pair_until - 1:
                self._pairable(False)
                self._bz("/org/bluez", BZ + ".AgentManager1", "UnregisterAgent", "(o)", (agent,))
            return False
        GLib.timeout_add_seconds(seconds, end)

    def send(self, report, data):
        path = self.reports[report]
        self.values[path] = data
        self.bus.emit_signal(None, path, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (BZ + ".GattCharacteristic1", {"Value": GLib.Variant("ay", data)}, [])))

    def close(self):
        if self.up:
            for path, iface, m, o in ((self.ADAPTER, "LEAdvertisingManager1", "UnregisterAdvertisement", "/adv"),
                                      (self.ADAPTER, "GattManager1", "UnregisterApplication", "")):
                try:
                    self.bus.call_sync(BZ, path, f"{BZ}.{iface}", m, GLib.Variant("(o)", (BLE_ROOT + o,)), None, 0, 2000, None)
                except GLib.Error:
                    pass
