"""Paired Bluetooth devices on this laptop (BlueZ)."""
from gi.repository import Gio, GLib

BZ = "org.bluez"
PROPS = "org.freedesktop.DBus.Properties"


class Bluetooth:
    def __init__(self, changed):
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.bus.signal_subscribe(BZ, PROPS, "PropertiesChanged", None, None, 0,
                                  lambda c, s, path, i, n, a: self._interesting(a) and changed())

    @staticmethod
    def _interesting(args):
        return {"Powered", "Connected", "Paired"} & set(args.unpack()[1])

    def _objects(self):
        try:
            return self.bus.call_sync(BZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                                      None, None, 0, 1500, None).unpack()[0]
        except GLib.Error:
            return {}

    def state(self):
        objs = self._objects()
        on = next((o[BZ + ".Adapter1"].get("Powered", False) for o in objs.values() if BZ + ".Adapter1" in o), None)
        if on is None:
            return None
        devs = [o[BZ + ".Device1"] for o in objs.values() if BZ + ".Device1" in o]
        return {"on": on, "devices": [{"id": d["Address"], "name": d.get("Alias", d["Address"]),
                                       "connected": d.get("Connected", False)} for d in devs if d.get("Paired")]}

    def power(self, on):
        for path, o in self._objects().items():
            if BZ + ".Adapter1" in o:
                self.bus.call(BZ, path, PROPS, "Set", GLib.Variant("(ssv)", (
                    BZ + ".Adapter1", "Powered", GLib.Variant("b", on))), None, 0, 5000, None, None)

    def connect(self, address, on, done):
        """done(error text or '')"""
        for path, o in self._objects().items():
            d = o.get(BZ + ".Device1")
            if d and d["Address"] == address and d.get("Paired"):
                def finish(bus, res):
                    try:
                        bus.call_finish(res)
                        done("")
                    except GLib.Error:
                        done(f"{d.get('Alias')} did not respond. Is it on and nearby?")
                self.bus.call(BZ, path, BZ + ".Device1", "Connect" if on else "Disconnect",
                              None, None, 0, 25000, None, finish)
                return
