/**
 * Chat box: type a prompt, press Enter, and it opens in Claude or ChatGPT on the web.
 * ChatGPT takes the prompt in the link. Claude warns about any prefilled link (a guard
 * against malicious links), so for Claude the prompt is copied and you paste it in.
 *
 * ?chat=full|glass|controls|off picks which part this page draws (see chat.css); the scene
 * picks the light or dark look. ?ai=claude|chatgpt sets the default; the last choice is
 * remembered. In the wallpaper the controls sit in a window of their own above the desktop
 * icons, over the glass the page draws: native GTK widgets on Linux, which mirror this
 * behaviour, and chat.html (?chat=controls) on Windows. With a host (wallpaper.py), the prompt
 * and the choice go to it: it opens the site, pastes into Claude, and remembers the choice.
 */
(() => {
  "use strict";

  const SITES = {
    claude: { url: () => "https://claude.ai/new", paste: true },
    chatgpt: { url: (q) => `https://chatgpt.com/?q=${encodeURIComponent(q)}`, paste: false },
  };

  const params = new URLSearchParams(location.search);
  const layer = params.get("chat") || "full";
  document.documentElement.dataset.chat = layer;

  // The light/dark theme is set by the scene (Wallpaper setTheme), not here.

  if (layer === "off" || layer === "glass") return;

  const host = (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.wallpaper) || window.wallpaperHost;
  const box = document.getElementById("chat");
  const input = box.querySelector("textarea");
  const send = box.querySelector(".send");
  const picks = [...box.querySelectorAll(".pick button")];

  const load = () => {
    try {
      return localStorage.getItem("koi-ai");
    } catch {
      return null;
    }
  };
  // A host remembers the choice itself and passes it back as ?ai=.
  let ai = (!host && load()) || params.get("ai") || "claude";
  if (!SITES[ai]) ai = "claude";

  function choose(name) {
    ai = name;
    for (const b of picks) b.setAttribute("aria-pressed", String(b.dataset.ai === ai));
    if (host) return;
    try {
      localStorage.setItem("koi-ai", ai);
    } catch {}
  }
  choose(ai);

  const update = () => (send.disabled = !input.value.trim());
  update();

  const placeholder = input.placeholder;
  let hintTimer = 0;
  /** Text in place of the placeholder for a few seconds; none puts the placeholder back. */
  function hint(text, seconds = 5) {
    clearTimeout(hintTimer);
    input.placeholder = text || placeholder;
    if (text) hintTimer = setTimeout(() => (input.placeholder = placeholder), seconds * 1000);
  }
  // A host that opens the prompt says how it went.
  window.wallpaperHint = hint;

  /** Clipboard API first; it's unavailable on file:// pages, so fall back to execCommand. */
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch {}
    const scratch = document.createElement("textarea");
    scratch.value = text;
    scratch.style.position = "fixed";
    scratch.style.opacity = "0";
    document.body.appendChild(scratch);
    scratch.select();
    try {
      document.execCommand("copy");
    } catch {}
    scratch.remove();
    input.focus();
  }

  async function submit() {
    const q = input.value.trim();
    if (!q) return;
    const site = SITES[ai];
    if (host) {
      host.postMessage(JSON.stringify({ chat: { ai, prompt: q } }));
      input.value = "";
      update();
      if (site.paste) hint("Opening Claude…", 25);
      return;
    }
    const url = site.url(q);
    if (site.paste) await copyText(q);
    window.open(url, "_blank", "noopener");
    input.value = "";
    update();
    if (site.paste) hint("Copied. Paste it into Claude with Ctrl+V");
  }

  for (const b of picks) {
    b.addEventListener("click", () => {
      choose(b.dataset.ai);
      if (host) host.postMessage(JSON.stringify({ ai }));
    });
  }
  send.addEventListener("click", submit);
  input.addEventListener("input", update);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      submit();
    }
  });
  // Clicks in the box shouldn't drop koi food on the pond below.
  box.addEventListener("pointerdown", (e) => e.stopPropagation());
})();
