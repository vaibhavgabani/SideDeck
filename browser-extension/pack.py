#!/usr/bin/python3
"""Packs this folder into ../SideDeck.crx, signed so browsers always see the same extension. Only needed after changes."""
import base64
import hashlib
import io
import json
import os
import struct
import subprocess
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
KEY = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "sidedeck", "extension.pem")
FILES = ["manifest.json", "background.js", "tab.js", "gemini.js", "icon128.png"]


def openssl(*args, data=None):
    return subprocess.run(["openssl", *args], input=data, capture_output=True, check=True).stdout


def field(number, data):
    """One length-delimited protobuf field."""
    def varint(n):
        out = b""
        while n > 127:
            out += bytes([n & 127 | 128])
            n >>= 7
        return out + bytes([n])
    return varint(number << 3 | 2) + varint(len(data)) + data


if not os.path.exists(KEY):
    os.makedirs(os.path.dirname(KEY), exist_ok=True)
    with os.fdopen(os.open(KEY, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as f:
        f.write(openssl("genrsa", "2048"))
public = openssl("rsa", "-in", KEY, "-pubout", "-outform", "DER")
digest = hashlib.sha256(public).digest()[:16]
ident = "".join(chr(97 + int(c, 16)) for c in digest.hex())

path = os.path.join(HERE, "manifest.json")
with open(path) as f:
    manifest = json.load(f)
manifest["key"] = base64.b64encode(public).decode()
with open(path, "w") as f:
    json.dump(manifest, f, indent=1)
    f.write("\n")

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    for name in FILES:
        with open(os.path.join(HERE, name), "rb") as f:
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), f.read(), zipfile.ZIP_DEFLATED)
signed = field(1, digest)
body = b"CRX3 SignedData\0" + struct.pack("<I", len(signed)) + signed + buf.getvalue()
proof = field(1, public) + field(2, openssl("dgst", "-sha256", "-sign", KEY, data=body))
header = field(2, proof) + field(10000, signed)
with open(os.path.join(HERE, "..", "SideDeck.crx"), "wb") as f:
    f.write(b"Cr24" + struct.pack("<II", 3, len(header)) + header + buf.getvalue())
with open(os.path.join(HERE, "..", "laptop", "extension.json"), "w") as f:
    json.dump({"id": ident, "version": manifest["version"]}, f)
    f.write("\n")
print(ident, manifest["version"])
