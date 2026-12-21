// Runs in each page: reports its main audio/video and obeys play, pause, seek, next, previous.
(() => {
  if (window.__sideDeck) return;
  window.__sideDeck = true;
  const $ = (s) => document.querySelector(s);
  const spotify = location.hostname === "open.spotify.com";
  const youtube = /(^|\.)youtube\.com$/.test(location.hostname);
  const btn = (id) => $(`[data-testid="${id}"]`);
  let known = false, last = null, show = null, want = false;

  // Sends the picture of this tab's video to the panel (H.264, up to 720p, 30 fps).
  function size(v) {
    const k = Math.min(1, 1280 / v.videoWidth, 720 / v.videoHeight);
    return [v.videoWidth, v.videoHeight].map((n) => Math.max(16, Math.round(n * k / 16) * 16)); // clean decoder edges
  }

  function stopShow() {
    const s = show;
    show = null;
    if (!s) return;
    try { s.reader.cancel(); } catch (e) { /* already closed */ }
    try { s.track.stop(); } catch (e) { /* already stopped */ }
    try { s.enc.close(); } catch (e) { /* already closed */ }
    try { s.port.disconnect(); } catch (e) { /* already closed */ }
  }

  async function startShow() {
    const v = spotify ? null : media();
    if (show || !v || !v.videoWidth) return;
    const [width, height] = size(v);
    const s = { v, dims: width + "x" + height, key: true };
    show = s;
    try {
      s.port = chrome.runtime.connect({ name: "video" });
      s.track = v.captureStream().getVideoTracks()[0];
      s.reader = new MediaStreamTrackProcessor({ track: s.track }).readable.getReader();
      s.enc = new VideoEncoder({
        error: () => stopShow(),
        output: (c) => {
          const b = new Uint8Array(c.byteLength);
          c.copyTo(b);
          let t = "";
          for (let i = 0; i < b.length; i += 8192) t += String.fromCharCode(...b.subarray(i, i + 8192));
          try { s.port.postMessage({ key: c.type === "key", data: btoa(t) }); } catch (e) { stopShow(); }
        },
      });
      s.enc.configure({ codec: "avc1.42E01F", width, height, bitrate: 3500000, framerate: 30,
        latencyMode: "realtime", avc: { format: "annexb" } });
      let next = 0, keyAt = 0;
      while (show === s) {
        const { value: f, done } = await s.reader.read();
        if (done) break;
        const now = performance.now();
        if (now >= next && s.enc.encodeQueueSize < 3) {
          const keyFrame = s.key || now - keyAt > 2500;
          if (keyFrame) { keyAt = now; s.key = false; }
          next = Math.max(next + 32, now - 16);
          s.enc.encode(f, { keyFrame });
        }
        f.close();
      }
    } catch (e) { /* protected or gone */ }
    if (show === s) stopShow();
  }

  function media() {
    if (youtube) {
      const v = $("#movie_player video") || $("ytmusic-player video");
      return v && v.duration ? v : null;
    }
    const all = [...document.querySelectorAll("video,audio")]
      .filter((m) => m.duration > 5 && !m.muted && (m.currentTime > 0 || !m.paused));
    return all.find((m) => !m.paused) || (all.includes(last) ? last : all[0]) || null;
  }

  const clock = (t) => (t || "").split(":").reduce((a, b) => a * 60 + (parseInt(b, 10) || 0), 0) * 1000;

  function state() {
    const md = navigator.mediaSession && navigator.mediaSession.metadata;
    const art = md && md.artwork && md.artwork.length ? md.artwork[md.artwork.length - 1].src : "";
    const base = { title: (md && md.title) || document.title, artist: (md && md.artist) || location.hostname.replace(/^www\./, ""), art };
    if (spotify) {
      const b = btn("control-button-playpause");
      if (!b || b.disabled) return null;
      return { ...base, playing: navigator.mediaSession.playbackState === "playing" || /pause/i.test(b.getAttribute("aria-label") || ""),
        position: clock(btn("playback-position")?.textContent), length: clock(btn("playback-duration")?.textContent),
        seek: false, next: true, prev: true };
    }
    const m = media();
    if (!m) return null;
    last = m;
    const live = !isFinite(m.duration);
    const id = youtube && new URLSearchParams(location.search).get("v");
    if (show && (show.v !== m || show.dims !== size(m).join("x"))) stopShow();   // quality changed
    if (want && !show && m.videoWidth) startShow();
    const [vw, vh] = m.videoWidth ? size(m) : [0, 0];
    return { ...base, vw, vh, live: !!show, art: id ? `https://i.ytimg.com/vi/${id}/hqdefault.jpg` : art,
      title: (md && md.title) || document.title.replace(/^\(\d+\) /, "").replace(/ - YouTube$/, ""),
      playing: !m.paused && !m.ended, position: Math.round(m.currentTime * 1000), length: live ? 0 : Math.round(m.duration * 1000),
      seek: !live, next: youtube && !!nextButton(), prev: !live };
  }

  const nextButton = () => $(".ytp-next-button") || $("ytmusic-player-bar .next-button");

  function report() {
    let s = null;
    try { s = state(); } catch (e) { /* page still loading */ }
    if (!s && !known) return;
    known = !!s;
    try { chrome.runtime.sendMessage({ state: s }).catch(() => {}); } catch (e) { clearInterval(timer); }
  }

  // ---- lyrics: the page's own subtitles, line by line ----------------------
  let reader = 0, turnedOn = false, said = null, track = null, tries = 0, triedAt = 0;
  const ccButton = () => $(".ytp-subtitles-button");

  function caption() {
    if (youtube) {
      // The button's label says "unavailable" even when subtitles work, so go by whether it stays on.
      const b = ccButton();
      if ($("#movie_player")?.classList.contains("ad-showing")) return "";
      if (!b) return null;
      if (b.getAttribute("aria-pressed") !== "true") {
        if (tries >= 4) return null;
        if (Date.now() - triedAt > 1500) {
          b.click();                       // subtitles must be on for the page to load them
          turnedOn = true;
          tries++;
          triedAt = Date.now();
        }
        return "";
      }
      tries = 0;
      return [...document.querySelectorAll(".caption-visual-line")].map((l) => l.textContent.trim()).filter(Boolean).join("\n")
        || [...document.querySelectorAll(".ytp-caption-segment")].map((l) => l.textContent).join(" ").trim();
    }
    const m = spotify ? null : media();
    if (!m) return null;
    const t = [...m.textTracks].find((x) => /subtitles|captions/.test(x.kind));
    if (!t) return null;
    if (t.mode === "disabled") { t.mode = "hidden"; track = t; }
    return [...(t.activeCues || [])].map((c) => c.text.replace(/<[^>]+>/g, "")).join("\n");
  }

  function lyrics(on) {
    if (!on) {
      clearInterval(reader);
      reader = 0;
      said = null;
      if (turnedOn && ccButton()?.getAttribute("aria-pressed") === "true") ccButton().click();
      if (track) track.mode = "disabled";
      turnedOn = false;
      track = null;
      tries = 0;
      return;
    }
    if (reader) return;
    reader = setInterval(() => {
      const c = caption(), key = c === null ? "\0" : c;
      if (key === said) return;
      said = key;
      chrome.runtime.sendMessage({ caption: { text: c || "", ok: c !== null } }).catch(() => lyrics(false));
    }, 150);
  }

  chrome.runtime.onMessage.addListener((m) => {
    if (m.cmd === "lyrics") return lyrics(m.value);
    if (m.cmd === "watch") { want = true; return void startShow(); }
    if (m.cmd === "unwatch") { want = false; return stopShow(); }
    if (m.cmd === "key") return void (show && (show.key = true));
    const v = spotify ? null : media();
    if (spotify) {
      const playing = state()?.playing;
      if (m.cmd === "toggle" || (m.cmd === "pause" && playing)) btn("control-button-playpause")?.click();
      if (m.cmd === "next") btn("control-button-skip-forward")?.click();
      if (m.cmd === "prev") btn("control-button-skip-back")?.click();
    } else if (v) {
      if (m.cmd === "toggle") v.paused ? v.play().catch(() => {}) : v.pause();
      if (m.cmd === "pause") v.pause();
      if (m.cmd === "seek") v.currentTime = m.value / 1000;
      if (m.cmd === "skip") v.currentTime = Math.max(0, Math.min(v.duration || 1e9, v.currentTime + m.value / 1000));
      if (m.cmd === "next") nextButton()?.click();
      if (m.cmd === "prev") {
        const p = $(".ytp-prev-button") || $("ytmusic-player-bar .previous-button");
        p && p.offsetParent && v.currentTime < 5 ? p.click() : (v.currentTime = 0);
      }
    }
    setTimeout(report, 150);
  });

  let queued = 0;
  const soon = () => { if (!queued) queued = setTimeout(() => { queued = 0; report(); }, 100); };
  for (const e of ["play", "pause", "seeked", "loadedmetadata", "ended", "emptied", "resize"]) document.addEventListener(e, soon, true);
  const timer = setInterval(report, 4000);
  report();
})();
