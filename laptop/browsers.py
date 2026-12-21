"""Adds the SideDeck extension to the browsers on this laptop, when the user presses Add."""
import json
import os
import shutil
import subprocess
import tempfile

from tabs import EXTENSION

CRX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "SideDeck.crx")
HOME = os.path.expanduser("~")
# name -> (id the extension reports, places its settings may live, folder the browser may read files from)
PERSONAL = {
    "Brave": ("brave", [("snap/brave/current/.config/BraveSoftware/Brave-Browser", "snap/brave/common"),
                        (".config/BraveSoftware/Brave-Browser", ".local/share")]),
    "Chromium": ("chromium", [("snap/chromium/common/chromium", "snap/chromium/common"),
                              (".config/chromium", ".local/share")]),
}
CHROME = "/usr/share/google-chrome/extensions"


def _entry(crx):
    return json.dumps({"external_crx": crx, "external_version": EXTENSION["version"]})


def _places(name):
    """[(settings folder, folder for the extension file)] that exist for this browser"""
    return [(os.path.join(HOME, s), os.path.join(HOME, f, "sidedeck")) for s, f in PERSONAL[name][1]
            if os.path.isdir(os.path.join(HOME, s))]


def _file(folder):
    return os.path.join(folder, "External Extensions", EXTENSION["id"] + ".json")


def found():
    """[(name, reported id, already added)] for each supported browser on this laptop"""
    out = [(n, PERSONAL[n][0], all(os.path.exists(_file(s)) for s, _ in _places(n))) for n in PERSONAL if _places(n)]
    if shutil.which("google-chrome"):
        out.append(("Chrome", "chrome", os.path.exists(f"{CHROME}/{EXTENSION['id']}.json")))
    return out


def _write(settings, files):
    os.makedirs(files, exist_ok=True)
    crx = os.path.join(files, "SideDeck.crx")
    shutil.copyfile(CRX, crx)
    os.makedirs(os.path.dirname(_file(settings)), exist_ok=True)
    with open(_file(settings), "w") as f:
        f.write(_entry(crx))


def add(name):
    """Returns '' or a message. The browser picks it up the next time it starts."""
    try:
        if name != "Chrome":
            for settings, files in _places(name):
                _write(settings, files)
            return ""
        # Chrome only accepts this from a system folder, so Ubuntu asks for the password.
        with tempfile.TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o755)
            entry = os.path.join(tmp, "entry.json")
            target = "/usr/share/sidedeck-extension/SideDeck.crx"
            with open(entry, "w") as f:
                f.write(_entry(target))
            os.chmod(entry, 0o644)
            r = subprocess.run(["pkexec", "sh", "-c", 'install -Dm644 "$1" "$2" && install -Dm644 "$3" "$4"', "sh",
                                os.path.realpath(CRX), target, entry, f"{CHROME}/{EXTENSION['id']}.json"])
        return "" if r.returncode == 0 else "Not added. Ubuntu needs your password for Chrome"
    except OSError as e:
        return f"Could not add it: {e.strerror}"


def refresh():
    """After a SideDeck update, hand the newer extension to browsers that already have it."""
    for name in PERSONAL:
        for settings, files in _places(name):
            try:
                with open(_file(settings)) as f:
                    if json.load(f).get("external_version") != EXTENSION["version"]:
                        _write(settings, files)
            except (OSError, ValueError):
                pass
