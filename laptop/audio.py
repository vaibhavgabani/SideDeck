"""Chooses where the laptop's sound plays and which microphone it uses.

Connected devices can be speakers or microphones too: each gets a virtual PipeWire sink or source whose
sound travels as plain PCM through the same ADB tunnel as everything else.
"""
import json
import os
import subprocess

ENV = {**os.environ, "LC_ALL": "C"}
PCM = ["--raw", "--format=s16le", "--rate=48000"]


def pactl(*args):
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5, env=ENV).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _list(kind):
    try:
        return json.loads(pactl("-f", "json", "list", kind) or "[]")
    except ValueError:
        return []


class Audio:
    def __init__(self, clients, changed):
        self.clients, self.changed = clients, changed
        self.out = self.mic = None         # "all" or "dev:<key>" while a virtual one is chosen
        self.home_out = self.home_mic = "" # hardware to return to
        self.out_mods, self.mic_mods = [], []
        self.out_keys, self.mic_key = set(), None
        self.cache = None
        for line in pactl("list", "short", "modules").splitlines():
            if "sidedeck_" in line:        # left behind by a crash
                pactl("unload-module", line.split()[0])

    def dirty(self):
        self.cache = None

    @staticmethod
    def _hardware(kind):
        def label(d):
            text = d.get("description") or d["name"]
            if text.startswith("Built-in Audio"):
                return "Laptop" if kind == "sinks" else "Laptop microphone"
            return text
        return [(d["name"], label(d)) for d in _list(kind)
                if not d["name"].startswith("sidedeck_") and not d["name"].endswith(".monitor")]

    def state(self):
        if self.cache is None:
            sinks, sources = self._hardware("sinks"), self._hardware("sources")
            sink, source = pactl("get-default-sink"), pactl("get-default-source")
            if not self.out and sink in dict(sinks):
                self.home_out = sink
            if not self.mic and source in dict(sources):
                self.home_mic = source
            self.cache = sinks, sources, self.out or sink, self.mic or source
        sinks, sources, sink, source = self.cache
        devs = [("dev:" + c.key, c.name) for c in self.clients() if c.active]
        outs = sorted(sinks + devs, key=lambda o: o[1] != "Laptop")
        if len(outs) > 1:
            outs.append(("all", "All"))
        return {"outs": [{"id": i, "name": n, "on": i == sink} for i, n in outs],
                "mics": [{"id": i, "name": n, "on": i == source} for i, n in sources + devs]}

    def _load(self, mods, *args):
        n = pactl("load-module", *args)
        if n.isdigit():
            mods.append(n)
        return n.isdigit()

    def _client(self, key):
        return next((c for c in self.clients() if c.key == key and c.active), None)

    # ---- output --------------------------------------------------------------
    def _speaker(self, c):
        ok = self._load(self.out_mods, "module-null-sink", f"sink_name=sidedeck_out_{c.key}", "rate=48000",
                        "channels=2", f'sink_properties=device.description="{self._safe(c.name)}"')
        if ok:
            self.out_keys.add(c.key)
            c.send({"t": "speaker", "on": True})
        return ok

    @staticmethod
    def _safe(name):
        return "".join(x if x.isalnum() or x in "-_+" else "_" for x in name) or "Device"

    def _drop_out(self):
        for c in self.clients():
            if c.key in self.out_keys:
                c.send({"t": "speaker", "on": False})
        for n in reversed(self.out_mods):
            pactl("unload-module", n)
        self.out_mods, self.out_keys = [], set()

    def set_out(self, choice):
        self.state()
        sinks = [n for n, _ in self._hardware("sinks")]
        was, self.out = self.out, None
        if was:
            pactl("set-default-sink", self.home_out)
            self._drop_out()
        if choice == "all":
            devs = [c for c in self.clients() if c.active and self._speaker(c)]
            # One sink copied to every output. (PipeWire 1.0's own module-combine-sink stops after a second.)
            if self._load(self.out_mods, "module-null-sink", "sink_name=sidedeck_all", "rate=48000", "channels=2",
                          'sink_properties=device.description="All_devices"'):
                for name in sinks + [f"sidedeck_out_{c.key}" for c in devs]:
                    self._load(self.out_mods, "module-loopback", "source=sidedeck_all.monitor", f"sink={name}",
                               "latency_msec=30", "source_dont_move=true", "sink_dont_move=true")
                self.out = "all"
                pactl("set-default-sink", "sidedeck_all")
        elif choice.startswith("dev:"):
            c = self._client(choice[4:])
            if c and self._speaker(c):
                self.out = choice
                pactl("set-default-sink", f"sidedeck_out_{c.key}")
        elif choice in sinks:
            self.home_out = choice
            pactl("set-default-sink", choice)
        self.dirty()
        self.changed()

    # ---- microphone ------------------------------------------------------------
    def _drop_mic(self):
        for c in self.clients():
            if c.key == self.mic_key:
                c.send({"t": "mic", "on": False})
        for n in reversed(self.mic_mods):
            pactl("unload-module", n)
        self.mic_mods, self.mic_key = [], None

    def set_mic(self, choice):
        self.state()
        was, self.mic = self.mic, None
        if was:
            pactl("set-default-source", self.home_mic)
            self._drop_mic()
        if choice.startswith("dev:"):
            c = self._client(choice[4:])
            name = f"sidedeck_mic_{c.key}" if c else ""
            if c and self._load(self.mic_mods, "module-null-sink", "sink_name=" + name, "rate=48000", "channels=1") and \
                    self._load(self.mic_mods, "module-remap-source", f"master={name}.monitor", f"source_name={name}_in",
                               f'source_properties=device.description="{self._safe(c.name)}_microphone"'):
                self.mic, self.mic_key = choice, c.key
                pactl("set-default-source", name + "_in")
                c.send({"t": "mic", "on": True})
        elif choice in [n for n, _ in self._hardware("sources")]:
            self.home_mic = choice
            pactl("set-default-source", choice)
        self.dirty()
        self.changed()

    # ---- device came or went -----------------------------------------------------
    def resume(self, c):
        """After a short drop, tell the device to carry on."""
        if c.key in self.out_keys:
            c.send({"t": "speaker", "on": True})
        if c.key == self.mic_key:
            c.send({"t": "mic", "on": True})

    def gone(self, c):
        if self.out == "dev:" + c.key:
            self.set_out(self.home_out)
        elif self.out == "all" and c.key in self.out_keys:
            self.set_out("all")
        if c.key == self.mic_key:
            self.set_mic(self.home_mic)

    def close(self):
        if self.out:
            self.set_out(self.home_out)
        if self.mic:
            self.set_mic(self.home_mic)

    # ---- moving the sound (runs in the socket's own thread) ------------------------
    def serve(self, c, role, sock):
        if role == "speaker" and c.key in self.out_keys:
            p = subprocess.Popen(["parec", *PCM, "--channels=2", "--latency-msec=20", "--client-name=SideDeck",
                                  f"--device=sidedeck_out_{c.key}.monitor"], stdout=subprocess.PIPE, env=ENV)
            move, done = (lambda: p.stdout.read1(7680)), sock.sendall
        elif role == "mic" and c.key == self.mic_key:
            p = subprocess.Popen(["pacat", "--playback", *PCM, "--channels=1", "--latency-msec=30",
                                  "--client-name=SideDeck", f"--device=sidedeck_mic_{c.key}"],
                                 stdin=subprocess.PIPE, bufsize=0, env=ENV)
            move, done = (lambda: sock.recv(4096)), p.stdin.write
        else:
            return
        try:
            while data := move():
                done(data)
        except OSError:
            pass
        finally:
            p.terminate()
            p.wait()
