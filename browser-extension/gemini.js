// Types a question from the panel into Gemini and sends the answer back as it is written.
(() => {
  if (window.__sideDeckGemini) return;
  window.__sideDeckGemini = true;
  const $ = (s) => document.querySelector(s);
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const tell = (text, done, error) => chrome.runtime.sendMessage({ answer: { text, done: !!done, error: !!error } }).catch(() => {});
  let turn = 0;

  async function until(find, ms) {
    for (const end = Date.now() + ms; Date.now() < end; await wait(150)) {
      const x = find();
      if (x) return x;
    }
    return null;
  }

  async function ask(text) {
    const mine = ++turn;
    const box = await until(() => $("rich-textarea .ql-editor") || $('div[contenteditable="true"][role="textbox"]'), 15000);
    if (!box) return tell("Gemini's text box was not found. Open Gemini on the laptop and check you are signed in.", true, true);
    const before = document.querySelectorAll("model-response").length;
    box.focus();
    document.execCommand("selectAll");
    document.execCommand("insertText", false, text);
    if (!box.innerText.trim()) {
      box.textContent = text;
      box.dispatchEvent(new InputEvent("input", { bubbles: true, data: text, inputType: "insertText" }));
    }
    const go = await until(() => [...document.querySelectorAll('button.send-button, button[aria-label*="Send" i]')]
      .find((b) => !b.disabled && b.getAttribute("aria-disabled") !== "true"), 5000);
    if (!go) return tell("Gemini's Send button was not found. Google may have changed the page.", true, true);
    go.click();
    let last = "", still = Date.now();
    for (const end = Date.now() + 180000; Date.now() < end && mine === turn; await wait(300)) {
      const all = document.querySelectorAll("model-response");
      const now = all.length > before ? (all[all.length - 1].querySelector("message-content") || all[all.length - 1]).innerText.trim() : "";
      if (now !== last) {
        last = now;
        still = Date.now();
        tell(now);
      } else if (now && Date.now() - still > 2500 && !$('button[aria-label*="Stop" i], .send-button.stop')) {
        return tell(now, true);
      }
    }
    if (mine === turn) tell(last || "Gemini did not answer in time.", true, !last);
  }

  chrome.runtime.onMessage.addListener((m, _s, reply) => {
    if (!m.ask) return;
    reply(true);
    ask(m.ask);
  });
})();
