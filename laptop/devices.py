"""Finds Android and FydeOS devices with ADB, by USB cable or Wi-Fi, and opens SideDeck on them."""
import concurrent.futures
import hashlib
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import time

from link import PORT

APK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "SideDeck.apk")
ALLOW = "Press Allow on the device, and tick \"Always allow from this computer\""
PKG = "io.github.vaibhavgabani.sidedeck"


def adb_path():
    sdk = os.path.expanduser("~/Android/Sdk/platform-tools/adb")
    return sdk if os.path.exists(sdk) else shutil.which("adb")      # the SDK one is newer and finds phones on Wi-Fi


def _run(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def _ip_json(*args):
    try:
        return json.loads(_run(["ip", "-j", *args])[1] or "[]")
    except ValueError:
        return []


def _open(ip, timeout=1.0):
    try:
        socket.create_connection((ip, 5555), timeout).close()
        return True
    except OSError:
        return False


def _mac(ip):
    return next((n["lladdr"] for n in _ip_json("neigh", "show", ip) if n.get("lladdr")), "")


def scan():
    """Addresses on this Wi-Fi with wireless debugging open: {ip: mac}"""
    mine = [r["prefsrc"] for r in _ip_json("-4", "route", "show", "default") if r.get("prefsrc")]
    ips = [str(h) for a in mine for h in ipaddress.ip_network(a + "/24", False).hosts() if str(h) != a]
    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        return {ip: _mac(ip) for ip, ok in zip(ips, ex.map(_open, ips)) if ok}


class Devices:
    """Saved devices live in cfg['devices']: key -> name, wifi (ip), mac, installed (APK stamp)."""

    def __init__(self, cfg, save):
        self.saved, self.save, self.adb = cfg["devices"], save, adb_path()
        self._tried = {}
        self._keys = {}                    # ADB serial -> device key

    def _adb(self, serial, *args, timeout=15):
        return _run([self.adb, "-s", serial, *args], timeout)

    # ---- wireless debugging (Android 11 and newer) ----------------------------
    def nearby(self):
        """What phones announce on this Wi-Fi: ({serial number: address}, {serial number: pairing address})"""
        found = {"_adb-tls-connect._tcp": {}, "_adb-tls-pairing._tcp": {}}
        code, out = _run([self.adb, "mdns", "services"], 5) if self.adb else (1, "")
        if (code or "unknown" in out) and shutil.which("avahi-browse"):    # Ubuntu's own ADB cannot search
            out = "\n".join("\t".join((p[3], p[4], f"{p[7]}:{p[8]}")) for k in found for p in (
                x.split(";") for x in _run(["avahi-browse", "-rpt", k], 6)[1].splitlines())
                if p[0] == "=" and p[2] == "IPv4" and len(p) > 8)
        for line in out.splitlines():
            name, _, rest = line.partition("\t")
            kind, _, address = rest.partition("\t")
            if kind.rstrip(".") in found and name.startswith("adb-") and address.count(".") == 3:
                found[kind.rstrip(".")][name[4:].rsplit("-", 1)[0]] = address.strip()
        return tuple(found.values())

    def pair(self, key, code):
        """Pair using the code on the phone's screen. Returns '' or a message."""
        address = self.nearby()[1].get(key)
        if not address:
            return "Open \"Pair device with pairing code\" on the phone again"
        try:
            r = subprocess.run([self.adb, "pair", address], input=code + "\n", capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return "The phone did not answer. Try again"
        if "Successfully paired" not in r.stdout + r.stderr:
            return "That code did not work. Check it, or open the pairing screen again for a new one"
        self.saved.setdefault(key, {})["paired"] = True
        self.save()
        return ""

    # ---- finding -----------------------------------------------------------
    def online(self):
        """({key: serial}, [serials waiting for the user to allow debugging]); USB wins over Wi-Fi."""
        ready, waiting = {}, []
        if not self.adb:
            return ready, waiting
        for line in _run([self.adb, "devices"])[1].splitlines()[1:]:
            serial, _, state = line.partition("\t")
            if state == "unauthorized":
                waiting.append(serial)
            if state != "device" or serial.startswith("emulator-"):
                continue
            if serial not in self._keys:
                key = self._adb(serial, "shell", "getprop", "ro.serialno")[1].strip() or serial
                self._keys[serial] = key.replace(":5555", "")
            key = self._keys[serial]
            if serial.endswith(":5555") and key in self.saved and self.saved[key].get("wifi") != serial[:-5]:
                self.saved[key].update(wifi=serial[:-5], mac=_mac(serial[:-5]))
                self.save()
            if key not in ready or not {":", "."} & set(serial):
                ready[key] = serial
        return ready, waiting

    def reach(self, key):
        """Serial for a saved device, reconnecting over Wi-Fi if needed; None when it is away."""
        ready, waiting = self.online()
        serial, d = ready.get(key), self.saved.get(key, {})
        if not serial and d.get("paired"):
            address = self.nearby()[0].get(key)      # the port changes every time, so ask each time
            if address:
                _run([self.adb, "connect", address], 10)
                serial = self.online()[0].get(key)
        if serial or not d.get("wifi"):
            return serial
        if d.get("pin") and time.monotonic() - self._tried.get(key, 0) < 120:
            return None                    # it has the direct link; look for ADB only now and then
        self._tried[key] = time.monotonic()
        ip = d["wifi"]
        if ip + ":5555" in waiting:
            return None                    # its "Allow debugging?" question is open; do not disturb it
        _run([self.adb, "disconnect", ip + ":5555"], 5)
        if not _open(ip, 2):
            # The router may have given it a new address; follow its hardware address.
            ip = next((i for i, m in scan().items() if m and m == d.get("mac")), None)
            if not ip:
                return None
            d["wifi"] = ip
            self.save()
        _run([self.adb, "connect", ip + ":5555"], 10)
        return self.online()[0].get(key)

    def add_wifi(self, ip, mac):
        """Pair with a new address. Returns (key, error)."""
        _run([self.adb, "connect", ip + ":5555"], 10)
        serial = ip + ":5555"
        for _ in range(20):                # time to press Allow on the device
            if self._adb(serial, "get-state", timeout=5)[1].endswith("device"):
                self.online()
                key = self._keys[serial]
                self.saved.setdefault(key, {}).update(wifi=ip, mac=mac)
                return key, ""
            _run(["sleep", "1"])
        return None, ALLOW

    def go_wireless(self, key):
        """Switch a USB device to Wi-Fi so the cable can be unplugged. Lasts until it restarts."""
        serial = self.online()[0].get(key)
        if not serial:
            return "Plug the device in first"
        out = self._adb(serial, "shell", "ip -4 addr show wlan0")[1]
        ip = next((w.split("/")[0] for w in out.split() if w.count(".") == 3 and "/" in w), None)
        if not ip:
            return "The device is not on Wi-Fi"
        self._adb(serial, "tcpip", "5555")
        for _ in range(10):
            _run(["sleep", "1"])
            if _open(ip, 1):
                break
        _run([self.adb, "connect", ip + ":5555"], 10)
        if not self._adb(ip + ":5555", "get-state", timeout=5)[1].endswith("device"):
            return "Could not switch to Wi-Fi. Are both on the same network?"
        self.saved[key].update(wifi=ip, mac=_mac(ip))
        self.save()
        return ""

    # ---- opening -----------------------------------------------------------
    def tunnel(self, key):
        """'' when the device can reach this laptop, otherwise a message."""
        if not self.adb:
            return "ADB is not installed"
        serial = self.reach(key)
        if not serial and self.saved.get(key, {}).get("wifi", "-") + ":5555" in self.online()[1]:
            return ALLOW
        if not serial:
            return "Not reachable. Is it on, and on the same Wi-Fi or USB cable?"
        code, out = self._adb(serial, "reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        return "" if code == 0 else f"Tunnel failed: {out[-100:]}"

    @staticmethod
    def _stamp():
        return str(os.path.getsize(APK)) + "-" + str(int(os.path.getmtime(APK))) if os.path.exists(APK) else ""

    def current(self, key):
        return self.saved.get(key, {}).get("installed") == self._stamp()

    def _same(self, serial):
        """True when exactly this SideDeck.apk is on the device, however it got there."""
        path = self._adb(serial, "shell", "pm", "path", PKG)[1].split("\n")[0].replace("package:", "").strip()
        if not path.startswith("/") or not os.path.exists(APK):
            return False
        with open(APK, "rb") as f:
            return self._adb(serial, "shell", "md5sum", path)[1].startswith(hashlib.md5(f.read()).hexdigest())

    def open(self, key, token):
        """Tunnel, install or update the app if needed, then open it. Returns '' or a message."""
        err = self.tunnel(key)
        if err:
            return err
        serial, d, stamp = self.online()[0].get(key), self.saved.setdefault(key, {}), self._stamp()
        if not d.get("name"):
            name = self._adb(serial, "shell", "settings get global device_name")[1].strip()
            if name in ("", "null"):
                name = self._adb(serial, "shell", "getprop ro.product.model")[1].strip()
            d["name"] = name[:40]
        if not self._same(serial):
            if not stamp:
                return "SideDeck.apk is missing"
            code, out = self._adb(serial, "install", "-r", "-g", APK, timeout=180)
            if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in out:      # signed by another build of SideDeck
                self._adb(serial, "uninstall", PKG)
                code, out = self._adb(serial, "install", "-g", APK, timeout=120)
            if "timed out" in out:
                return "The phone is waiting for you: unlock it, connect again and approve the install"
            if "VERIFICATION_FAILURE" in out:
                return "Play Protect stopped the install. Connect again, and on the phone choose More details, Install anyway"
            if code:
                return f"Install failed: {out[-120:]}"
        if d.get("installed") != stamp:
            # Lets the device's own brightness slider work; same as "Modify system settings".
            self._adb(serial, "shell", "appops", "set", PKG, "WRITE_SETTINGS", "allow")
            for p in ("RECORD_AUDIO", "BLUETOOTH_CONNECT", "POST_NOTIFICATIONS"):    # when installed by hand
                self._adb(serial, "shell", "pm", "grant", PKG, "android.permission." + p)
            d["installed"] = stamp
        self.save()
        args = ["-n", f"{PKG}/.MainActivity", "--es", "token", token, "--es", "id", key]
        code, out = self._adb(serial, "shell", "am", "start", "--windowingMode", "1", *args)
        if code or "Error" in out:
            code, out = self._adb(serial, "shell", "am", "start", *args)
        return "" if code == 0 and "Error" not in out else f"Could not open SideDeck: {out[-120:]}"
