// Passes media state from tabs to the SideDeck app on this laptop, and commands back.
const URL_ = "ws://127.0.0.1:7392/tabs";
let ws = null;
const frames = new Map(); // "tab:frame" -> state

function send(m) {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify(m));
}

function list() {
  send({ t: "tabs", tabs: [...frames].map(([id, s]) => ({ id, ...s })) });
}

function connect() {
  if (ws && ws.readyState < 2) return;
  ws = new WebSocket(URL_);
  ws.onopen = () => {
    const names = (navigator.userAgentData?.brands || []).map((b) => b.brand).join();
    send({ t: "hello", browser: /Brave/.test(names) ? "brave" : /Google Chrome/.test(names) ? "chrome" : "other" });
    list();
  };
  ws.onerror = () => {};
  ws.onmessage = async (e) => {
    const m = JSON.parse(e.data);
    if (m.cmd === "ask") return ask(m.value);
    if (!frames.has(m.id)) return;
    if (m.cmd === "art") return art(m.id);
    const [tab, frame] = m.id.split(":").map(Number);
    chrome.tabs.sendMessage(tab, m, { frameId: frame }).catch(() => drop(tab));
  };
}

async function ask(text) {
  try {
    let [tab] = await chrome.tabs.query({ url: "https://gemini.google.com/*" });
    if (tab && tab.discarded) await chrome.tabs.reload(tab.id);
    if (!tab) tab = await chrome.tabs.create({ url: "https://gemini.google.com/app", active: false });
    for (let i = 0; i < 40; i++) {         // wait until the page answers
      if (await chrome.tabs.sendMessage(tab.id, { ask: text }, { frameId: 0 }).catch(() => null)) return;
      if (i === 4) chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["gemini.js"] }).catch(() => {});
      await new Promise((r) => setTimeout(r, 500));
    }
    throw new Error("Gemini did not load");
  } catch (e) {
    send({ t: "answer", text: e.message, done: true, error: true });
  }
}

async function art(id) {
  const url = frames.get(id)?.art;
  let data = "";
  try {
    const b = await (await fetch(url)).blob();
    if (b.type.startsWith("image/") && b.size < 1500000) {
      const a = new Uint8Array(await b.arrayBuffer());
      let s = "";
      for (let i = 0; i < a.length; i += 8192) s += String.fromCharCode(...a.subarray(i, i + 8192));
      data = btoa(s);
    }
  } catch (e) { /* no cover */ }
  send({ t: "art", url, data });
}

function drop(tab) {
  let hit = false;
  for (const k of [...frames.keys()]) if (k.startsWith(tab + ":")) hit = frames.delete(k);
  if (hit) list();
}

chrome.runtime.onMessage.addListener((m, sender) => {
  if (!sender.tab) return;
  if (m.caption) return send({ t: "caption", ...m.caption });
  if (m.answer) return send({ t: "answer", ...m.answer });
  const id = `${sender.tab.id}:${sender.frameId}`;
  m.state ? frames.set(id, m.state) : frames.delete(id);
  connect();
  list();
});
chrome.runtime.onConnect.addListener((port) => {
  port.onMessage.addListener((m) => {
    if (!ws || ws.readyState !== 1 || ws.bufferedAmount > 1500000) return;
    const s = atob(m.data), b = new Uint8Array(s.length + 1);
    b[0] = m.key ? 1 : 0;
    for (let i = 0; i < s.length; i++) b[i + 1] = s.charCodeAt(i);
    ws.send(b);
  });
});
chrome.tabs.onRemoved.addListener(drop);
chrome.tabs.onUpdated.addListener((tab, c) => { if (c.status === "loading") drop(tab); });

async function reach() { // tabs that were open before the extension started
  for (const t of await chrome.tabs.query({}))
    if (!t.discarded) chrome.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, files: ["tab.js"] }).catch(() => {});
}
chrome.runtime.onInstalled.addListener(reach);
chrome.alarms.create("link", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
setInterval(() => send({ t: "ping" }), 20000); // keeps the link alive
connect();
