"""Direct Wi-Fi link to the SideDeck app, with no debugging needed on the device.

The app listens on port 7390 and the laptop connects to it, so the laptop's firewall stays closed. Every
connection is TLS where both ends show their own certificate. A device is trusted only if its certificate is the
one saved when it was paired, and pairing means the user saw the same 6-digit code on both screens.
"""
import concurrent.futures
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import ssl
import struct
import subprocess
import threading
import time

PORT = 7390


class SecureSocket:
    """A TLS client socket that one thread may read while another writes (Python's own SSLSocket may not)."""

    def __init__(self, ip, context, timeout):
        self.raw = socket.create_connection((ip, PORT), timeout)
        self.raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._in, self._out = ssl.MemoryBIO(), ssl.MemoryBIO()
        self._tls = context.wrap_bio(self._in, self._out)
        self._lock, self._sending = threading.Lock(), threading.Lock()
        try:
            while True:
                try:
                    self._tls.do_handshake()
                    break
                except ssl.SSLWantReadError:
                    self._flush()
                    self._fill()
            self._flush()
        except (OSError, ssl.SSLError):
            self.close()
            raise
        self.peer = hashlib.sha256(self._tls.getpeercert(True)).hexdigest()

    def _fill(self):
        data = self.raw.recv(65536)
        if not data:
            raise ConnectionError("closed")
        with self._lock:
            self._in.write(data)

    def _flush(self):
        with self._sending:
            with self._lock:
                data = self._out.read()
            if data:
                self.raw.sendall(data)

    def recv(self, n):
        while True:
            with self._lock:
                try:
                    return self._tls.read(n)
                except ssl.SSLWantReadError:
                    pass
                except ssl.SSLZeroReturnError:
                    return b""
            try:
                self._fill()
            except ConnectionError:
                return b""

    def sendall(self, data):
        with self._sending:                # keeps encrypted records in order
            with self._lock:
                view = memoryview(data)
                while view:
                    view = view[self._tls.write(view):]
                out = self._out.read()
            self.raw.sendall(out)

    def stay(self):
        """No more timeouts, but notice within seconds when the device leaves the network."""
        self.raw.settimeout(None)
        for level, name, value in ((socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1), (socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 5),
                                   (socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 3), (socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3),
                                   (socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 12000)):
            self.raw.setsockopt(level, name, value)

    def settimeout(self, t):
        self.raw.settimeout(t)

    def setsockopt(self, *a):
        self.raw.setsockopt(*a)

    def close(self):
        try:
            self.raw.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.raw.close()

    # ---- small JSON messages used before the normal protocol starts ------------
    def put(self, **msg):
        data = json.dumps(msg).encode()
        self.sendall(struct.pack(">I", len(data)) + data)

    def get(self):
        def exactly(n):
            data = b""
            while len(data) < n:
                part = self.recv(n - len(data))
                if not part:
                    raise ConnectionError("closed")
                data += part
            return data
        n = struct.unpack(">I", exactly(4))[0]
        if n > 4096:
            raise ValueError("too long")
        msg = json.loads(exactly(n))
        if not isinstance(msg, dict):
            raise ValueError("not a message")
        return msg


def _digest(label, *parts):
    return hashlib.sha256(b"|".join([b"SideDeck " + label, *(p.encode() for p in parts)])).hexdigest()


class Pairing:
    """One attempt. The laptop commits to its random number before seeing the device's, so nobody in the middle
    can steer both screens to the same code."""

    def __init__(self, sock, mine, host):
        self.sock = sock
        nonce = secrets.token_hex(16)
        sock.put(role="pair", host=host, commit=_digest(b"commit", sock.peer, mine, nonce))
        r = sock.get()
        if r.get("error"):
            raise ValueError(str(r["error"])[:120])
        theirs = str(r["nonce"])
        self.name, self.key = str(r["name"])[:40], str(r["id"])[:64]
        if len(theirs) != 32 or not self.key:
            raise ValueError("Unexpected answer")
        sock.put(nonce=nonce)
        self.code = f"{int(_digest(b'code', sock.peer, mine, theirs, nonce)[:15], 16) % 1000000:06d}"

    def finish(self, matches):
        """Call when the user has answered here; waits for the answer on the device. True when paired."""
        try:
            self.sock.put(ok=bool(matches))
            if not matches:
                return False
            self.sock.settimeout(120)
            return self.sock.get().get("ok") is True
        except (OSError, ValueError, ssl.SSLError):
            return False
        finally:
            self.sock.close()


class Direct:
    def __init__(self, folder, saved, save, adopt):
        self.saved, self.save, self.adopt = saved, save, adopt
        self.cert = os.path.join(folder, "laptop.pem")
        if not os.path.exists(self.cert):
            pem = b""
            for args in (["ecparam", "-name", "prime256v1", "-genkey", "-noout"],):
                pem = subprocess.run(["openssl", *args], capture_output=True, check=True).stdout
            crt = subprocess.run(["openssl", "req", "-new", "-x509", "-key", "/dev/stdin", "-days", "7300", "-subj", "/CN=SideDeck"],
                                 input=pem, capture_output=True, check=True).stdout
            with os.fdopen(os.open(self.cert, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(pem + crt)
        with open(self.cert) as f:
            text = f.read()
        self.mine = hashlib.sha256(ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERT"):])).hexdigest()
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.check_hostname = False        # devices have no names to check: the saved certificate decides
        self.context.verify_mode = ssl.CERT_NONE
        self.context.load_cert_chain(self.cert)
        self.last_scan = 0

    def _open(self, ip, timeout=4):
        return SecureSocket(ip, self.context, timeout)

    # ---- finding ---------------------------------------------------------------
    @staticmethod
    def _addresses():
        """This laptop's own networks (at most 254 neighbours each)."""
        try:
            routes = json.loads(subprocess.run(["ip", "-j", "-4", "route", "show", "default"], capture_output=True,
                                               text=True, timeout=5).stdout or "[]")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            routes = []
        mine = {r["prefsrc"] for r in routes if r.get("prefsrc")}
        return [str(h) for a in mine for h in ipaddress.ip_network(a + "/24", False).hosts() if str(h) not in mine]

    def _probe(self, ip):
        try:
            socket.create_connection((ip, PORT), 0.8).close()
            s = self._open(ip)
        except (OSError, ssl.SSLError):
            return None
        try:
            s.put(role="probe")
            r = s.get()
            return {"ip": ip, "pin": s.peer, "key": str(r["id"])[:64], "name": str(r["name"])[:40]}
        except (OSError, ValueError, KeyError, ssl.SSLError):
            return None
        finally:
            s.close()

    def discover(self):
        """Devices with SideDeck open on this Wi-Fi: [{ip, pin, key, name}]"""
        self.last_scan = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(64) as ex:
            found = [r for r in ex.map(self._probe, self._addresses()) if r]
        for d in self.saved.values():
            for r in found:
                if d.get("pin") == r["pin"] and d.get("ip") != r["ip"]:
                    d["ip"] = r["ip"]
                    self.save()
        return found

    # ---- connecting ------------------------------------------------------------
    def dial(self, key, role):
        """Open one connection to a paired device and hand it over. True when it worked."""
        d = self.saved.get(key, {})
        for ip in dict.fromkeys(i for i in (d.get("ip"), d.get("wifi")) if i):
            try:
                s = self._open(ip, 3)
            except (OSError, ssl.SSLError):
                continue
            if not d.get("pin") or not hmac.compare_digest(s.peer, d["pin"]):
                s.close()                  # some other device has this address now
                continue
            try:
                s.put(role=role)
            except (OSError, ssl.SSLError):
                s.close()
                continue
            if d.get("ip") != ip:
                d["ip"] = ip
                self.save()
            threading.Thread(target=self.adopt, args=(s, key), daemon=True).start()
            return True
        return False

    def reach(self, key, search=False):
        """Bring up the control connection, looking around the network if the address changed."""
        if self.dial(key, "control"):
            return True
        if search or time.monotonic() - self.last_scan > 30:
            pin = self.saved.get(key, {}).get("pin")
            if any(r["pin"] == pin for r in self.discover()):
                return self.dial(key, "control")
        return False

    def pair(self, ip, host):
        """Start pairing; the result holds the code to show."""
        return Pairing(self._open(ip, 8), self.mine, host)

    def trust(self, key, name, pin, ip=None):
        for other in [k for k, d in self.saved.items() if k != key and (
                d.get("pin") == pin or (name and d.get("name") == name and not d.get("pin")))]:
            self.saved.pop(other)          # the same device, known before under another id (often from ADB)
        d = self.saved.setdefault(key, {})
        d.update(name=name or d.get("name", ""), pin=pin)
        if ip:
            d["ip"] = ip
        self.save()
