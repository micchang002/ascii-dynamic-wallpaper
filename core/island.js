/**
 * The Dynamic Island: a black pill at the top centre of the screen that springs open
 * while the pointer rests on it. Open, it has four views (now playing, the system, the
 * calendar, and Ask Claude); closed, it shows the handiest one-liner: what's playing,
 * the next meeting when it's close, else the CPU.
 *
 * ?island=1 turns it on (the scene menu has a switch for it). ?inset=top,right,bottom,left (px,
 * what a taskbar covers) moves it below anything along the top edge.
 *
 * The host fills it in (wallpaper_win.py's Island): window.wallpaperMedia(m | null) with what is
 * playing ({app, title, artist, playing, position, duration, at, canPrev, canNext, art}) and
 * wallpaperMediaArt(id, url) with its cover; wallpaperCalendar({source, events: [{title,
 * location, start, end, allDay}]}) with the next events (times in ms); the system readings come
 * through core/app.js (wallpaperStats). The page posts {islandAction: "hello"} once it is up,
 * "media" with do: "toggle" | "next" | "prev", and "ask": with the prompt from a page that can
 * take the keyboard, or with the field's rect from a wallpaper that can't (the host lays a box
 * to type in over it, and calls wallpaperIslandAsk(true | false) while it is there).
 * wallpaperIslandHint(text, seconds) says how a prompt went. Without a host the views say so,
 * and Ask Claude copies the prompt and opens claude.ai.
 *
 * Like the menu, a host that relays the pointer calls Wallpaper.island.hover(x, y) and
 * .click(x, y) (core/app.js).
 */
(() => {
  "use strict";

  const params = new URLSearchParams(location.search);
  if (params.get("island") !== "1") return;

  const host = (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.wallpaper) || window.wallpaperHost;
  const post = (message) => host && host.postMessage(JSON.stringify(message));

  const icon = (d, cls = "") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path fill-rule="evenodd" d="${d}"/></svg>`;
  const ICON = {
    prev: icon("M6 5h2v14H6zM20 5v14L9.5 12z"),
    next: icon("M16 5h2v14h-2zM4 5v14l10.5-7z"),
    play: icon("M7 4.5v15L20 12z", "play-icon"),
    pause: icon("M6 4.5h4v15H6zM14 4.5h4v15h-4z", "pause-icon"),
    music: icon("M8 5l12-2v12.5a2.5 2.5 0 1 1-2-2.45V7.1L10 8.4v9.1a2.5 2.5 0 1 1-2-2.45z"),
    chip: icon("M9 2h2v3h2V2h2v3h1a3 3 0 0 1 3 3v1h3v2h-3v2h3v2h-3v1a3 3 0 0 1-3 3h-1v3h-2v-3h-2v3H9v-3H8a3 3 0 0 1-3-3v-1H2v-2h3v-2H2V9h3V8a3 3 0 0 1 3-3h1zM9 9v6h6V9z"),
    calendar: icon("M7 2h2v2h6V2h2v2h2a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2zM5 9v10h14V9zM7 11h4v4H7z"),
    spark: icon("M12 2l1.6 6.1L19 5l-3.1 5.4L22 12l-6.1 1.6L19 19l-5.4-3.1L12 22l-1.6-6.1L5 19l3.1-5.4L2 12l6.1-1.6L5 5l5.4 3.1z"),
    send: icon("M12 4l7 7-1.4 1.4-4.6-4.6V20h-2V7.8l-4.6 4.6L5 11z"),
  };
  const BARS = '<span class="bars" aria-hidden="true"><i></i><i></i><i></i><i></i></span>';
  // pathLength 100: a dasharray of "p 100" fills p%.
  const RING = '<svg class="ring" viewBox="0 0 36 36" aria-hidden="true"><circle class="track" cx="18" cy="18" r="15"/><circle class="value" cx="18" cy="18" r="15" pathLength="100" stroke-dasharray="0 100"/></svg>';
  const gauge = (kind, label) =>
    `<div class="gauge g-${kind}"><div class="dial">${RING}<b class="num">–</b></div><span class="label">${label}</span><small class="sub"></small></div>`;

  const root = document.createElement("div");
  root.id = "island";
  root.className = "paused";
  root.setAttribute("role", "region");
  root.setAttribute("aria-label", "Dynamic Island");
  root.innerHTML = `
    <div class="compact" aria-hidden="true">
      <span class="lead"><span class="art"></span>${RING}</span>
      <span class="trail">${BARS}<span class="chip"></span></span>
    </div>
    <div class="expanded">
      <div class="top">
        <span class="date"></span>
        <span class="tabs" role="tablist">
          <button type="button" role="tab" data-view="media" aria-label="Now playing">${ICON.music}</button>
          <button type="button" role="tab" data-view="system" aria-label="System">${ICON.chip}</button>
          <button type="button" role="tab" data-view="calendar" aria-label="Calendar">${ICON.calendar}</button>
          <button type="button" role="tab" data-view="claude" class="tab-claude" aria-label="Ask Claude">${ICON.spark}</button>
        </span>
        <span class="time"></span>
      </div>
      <div class="views">
        <section class="view" data-view="media">
          <div class="media">
            <span class="art"></span>
            <div class="track"><div class="title"></div><div class="artist"></div></div>
            <div class="controls">
              <button type="button" class="prev" aria-label="Previous">${ICON.prev}</button>
              <button type="button" class="play" aria-label="Play or pause">${ICON.pause}${ICON.play}</button>
              <button type="button" class="next" aria-label="Next">${ICON.next}</button>
            </div>
          </div>
          <div class="progress"><span class="pos"></span><span class="rail"><b></b></span><span class="dur"></span></div>
        </section>
        <section class="view" data-view="system">
          ${gauge("cpu", "CPU")}${gauge("gpu", "GPU")}${gauge("mem", "Memory")}
          <div class="facts">
            <div><span>Uptime</span><b class="f-up">–</b></div>
            <div><span>Load</span><b class="f-load">–</b></div>
            <div><span>Temp</span><b class="f-temp">–</b></div>
          </div>
        </section>
        <section class="view" data-view="calendar"><div class="events"></div></section>
        <section class="view" data-view="claude">
          <div class="claude-head"><span class="spark">${ICON.spark}</span><b>Ask Claude</b><span class="claude-note"></span></div>
          <div class="ask">
            <button type="button" class="ask-open">How can I help you today?</button>
            <input class="ask-input" type="text" placeholder="How can I help you today?" aria-label="Ask Claude" autocomplete="off" />
            <button type="button" class="ask-send" aria-label="Send">${ICON.send}</button>
          </div>
        </section>
      </div>
    </div>`;

  const $ = (selector) => root.querySelector(selector);
  const inset = (params.get("inset") || "").split(",").map(Number);
  if (inset.length === 4 && inset.every((v) => Number.isFinite(v) && v >= 0)) root.style.top = `${10 + inset[0]}px`;

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const clockTime = (ms) => new Date(ms).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const weekday = (ms) => new Date(ms).toLocaleDateString(undefined, { weekday: "short" });
  const sameDay = (a, b) => new Date(a).toDateString() === new Date(b).toDateString();
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const setRing = (svg, pct) => svg.querySelector(".value").setAttribute("stroke-dasharray", `${Math.max(0, Math.min(100, pct)).toFixed(1)} 100`);

  // ------------------------------------------------------------------ what the host sends

  let media = null, art = { id: null, url: null }, stats = null, calendar = null;

  window.wallpaperMedia = (m) => {
    media = m && typeof m === "object" && m.title ? m : null;
    renderMedia();
    renderCompact();
  };
  window.wallpaperMediaArt = (id, url) => {
    art = { id, url: typeof url === "string" && url.startsWith("data:image/") ? url : null };
    renderMedia();
    renderCompact();
  };
  window.wallpaperCalendar = (c) => {
    calendar = c && Array.isArray(c.events) ? c : null;
    renderCalendar();
    renderCompact();
  };

  // ------------------------------------------------------------------ now playing

  function renderMedia() {
    const m = media;
    root.classList.toggle("has-media", !!m);
    root.classList.toggle("paused", !m || !m.playing);
    $(".title").textContent = m ? m.title : "Nothing playing";
    $(".artist").textContent = m
      ? [m.artist, m.app].filter(Boolean).join(" · ")
      : host ? "Play something: Spotify, a browser tab…" : "Needs the wallpaper app";
    const cover = m && m.art && art.id === m.art && art.url ? `url("${art.url}")` : "";
    for (const el of root.querySelectorAll(".art")) el.style.backgroundImage = cover;
    $(".play").disabled = !m;
    $(".prev").disabled = !m || !m.canPrev;
    $(".next").disabled = !m || !m.canNext;
    $(".progress").hidden = !m || !m.duration;
    tickProgress();
  }

  function tickProgress() {
    const m = media;
    if (!m || !m.duration) return;
    const pos = Math.min(m.duration, m.position + (m.playing ? Math.max(0, Date.now() - m.at) / 1000 : 0));
    $(".pos").textContent = mmss(pos);
    $(".dur").textContent = mmss(m.duration);
    $(".rail b").style.width = `${(pos / m.duration) * 100}%`;
  }

  function mediaCommand(what) {
    if (!media) return;
    post({ islandAction: "media", do: what });
    if (what === "toggle") {
      // Show it at once; the host's next reading confirms it.
      media = { ...media, playing: !media.playing, position: media.position + (media.playing ? (Date.now() - media.at) / 1000 : 0), at: Date.now() };
      renderMedia();
      renderCompact();
    }
  }
  $(".play").addEventListener("click", () => mediaCommand("toggle"));
  $(".prev").addEventListener("click", () => mediaCommand("prev"));
  $(".next").addEventListener("click", () => mediaCommand("next"));

  // ------------------------------------------------------------------ system

  function uptime(s) {
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
  }

  function renderStats() {
    const s = stats;
    const set = (kind, pct, num, sub) => {
      const g = $(`.g-${kind}`);
      setRing(g.querySelector(".ring"), pct);
      g.querySelector(".num").textContent = num;
      g.querySelector(".sub").textContent = sub;
      g.classList.toggle("hot", pct >= 85);
    };
    if (!s) {
      for (const kind of ["cpu", "gpu", "mem"]) set(kind, 0, "–", host ? "" : "no host");
      return;
    }
    const cpu = s.cpu || {}, mem = s.mem || {}, gpu = s.gpu;
    set("cpu", cpu.total || 0, `${Math.round(cpu.total || 0)}%`, cpu.cores ? `${cpu.cores.length} cores` : "");
    if (gpu) set("gpu", gpu.util, `${Math.round(gpu.util)}%`, `${gpu.memUsed.toFixed(1)}/${Math.round(gpu.memTotal)} GB`);
    else set("gpu", 0, "–", "none found");
    const memPct = mem.total ? (mem.used / mem.total) * 100 : 0;
    set("mem", memPct, `${Math.round(memPct)}%`, mem.total ? `${mem.used.toFixed(1)}/${Math.round(mem.total)} GB` : "");
    $(".f-up").textContent = s.uptime ? uptime(s.uptime) : "–";
    $(".f-load").textContent = s.load ? s.load[0].toFixed(2) : "–";
    const temp = cpu.temp != null ? cpu.temp : gpu && gpu.temp != null ? gpu.temp : null;
    $(".f-temp").textContent = temp != null ? `${Math.round(temp)}°C` : "–";
  }

  // ------------------------------------------------------------------ calendar

  /** Events not over yet, soonest first. */
  const upcoming = () => (calendar ? calendar.events.filter((e) => e.end > Date.now()) : []);

  /** The next timed event that is on now or starts within `minutes`. */
  function soon(minutes) {
    const now = Date.now();
    return upcoming().find((e) => !e.allDay && e.start - now < minutes * 60000) || null;
  }

  function relative(e, now) {
    if (e.start <= now) return "now";
    const m = Math.round((e.start - now) / 60000);
    if (m < 60) return `in ${m}m`;
    return sameDay(e.start, now) ? `in ${Math.round(m / 60)}h` : "";
  }

  function when(e, now) {
    if (e.allDay) return sameDay(e.start, now) || e.start < now ? "All day" : `${weekday(e.start)}`;
    const t = clockTime(e.start);
    return sameDay(e.start, now) ? t : `${weekday(e.start)} ${t}`;
  }

  function renderCalendar() {
    const box = $(".events"), now = Date.now();
    const tab = $('.tabs [data-view="calendar"]');
    tab.title = calendar && calendar.source ? `Calendar: ${calendar.source}` : "Calendar";
    if (!calendar) {
      box.innerHTML = `<div class="empty">${host ? "Reading the calendar…" : "Needs the wallpaper app"}</div>`;
      return;
    }
    if (!calendar.source) {
      box.innerHTML = '<div class="empty">Open Outlook, or start the wallpaper once with<br><code>--calendar &lt;iCal link&gt;</code></div>';
      return;
    }
    const events = upcoming();
    if (!events.length) {
      box.innerHTML = '<div class="empty">Nothing coming up this week</div>';
      return;
    }
    const rows = events.slice(0, 3).map((e) => {
      const on = e.start <= now && !e.allDay;
      const where = e.location ? `<em> · ${esc(e.location)}</em>` : "";
      return `<div class="ev${on ? " now" : ""}"><i></i><span class="when">${esc(when(e, now))}</span>` +
        `<span class="what">${esc(e.title)}${where}</span><span class="rel">${relative(e, now)}</span></div>`;
    });
    if (events.length > 3) rows.push(`<div class="more">${events.length - 3} more this week</div>`);
    box.innerHTML = rows.join("");
  }

  // ------------------------------------------------------------------ closed

  function renderCompact() {
    const next = soon(60);
    root.classList.toggle("lead-art", !!media);
    root.classList.toggle("trail-bars", !!(media && media.playing));
    const chip = $(".chip");
    if (media && media.playing) chip.textContent = "";
    else if (next) chip.innerHTML = `<i class="cal-dot"></i><span class="ev-title">${esc(next.title)}</span> ${esc(relative(next, Date.now()))}`;
    else chip.textContent = clockTime(Date.now());
    chip.classList.toggle("event", !(media && media.playing) && !!next);
    setRing($(".compact .ring"), stats && stats.cpu ? stats.cpu.total : 0);
  }

  // ------------------------------------------------------------------ views

  let view = "media", picked = false;
  function setView(name) {
    view = name;
    for (const el of root.querySelectorAll("[data-view]")) {
      const on = el.dataset.view === view;
      el.classList.toggle("on", on);
      if (el.getAttribute("role") === "tab") el.setAttribute("aria-selected", String(on));
    }
  }
  /** What is worth seeing first: what's playing, the next meeting if it's soon, the system. */
  const bestView = () => (media ? "media" : soon(120) ? "calendar" : "system");
  // Set while a relayed click (Wallpaper.island.click) runs a button's handler.
  let relayedClick = false;
  for (const tab of root.querySelectorAll(".tabs button")) {
    tab.addEventListener("click", () => {
      picked = true;
      setView(tab.dataset.view);
      if (view === "claude") ask(relayedClick);
    });
  }

  const dateEl = $(".date"), timeEl = $(".time");
  function tick() {
    const now = new Date();
    dateEl.textContent = now.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
    timeEl.textContent = now.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    tickProgress();
    renderCompact();
    if (root.classList.contains("open") && view === "calendar") renderCalendar();
  }

  // ------------------------------------------------------------------ open and close

  // Open while the pointer is over it, while a prompt is being typed into it, or while the
  // host's ask box is over it; close a moment after none of those holds.
  let closing = 0, hovering = false, typing = false, held = false, openedAt = 0;
  function update() {
    clearTimeout(closing);
    if (hovering || typing || held) {
      if (!root.classList.contains("open")) {
        if (!picked) setView(bestView());
        renderCalendar();
        renderStats();
        tick();
        openedAt = performance.now();
      }
      root.classList.add("open");
    } else {
      closing = setTimeout(() => {
        root.classList.remove("open");
        picked = false;
      }, 250);
    }
  }
  function setHovering(over) {
    if (over === hovering) return;
    hovering = over;
    update();
  }
  root.addEventListener("pointerenter", () => setHovering(true));
  root.addEventListener("pointerleave", () => setHovering(false));

  // ------------------------------------------------------------------ Ask Claude

  const askOpen = $(".ask-open"), askInput = $(".ask-input"), note = $(".claude-note");
  const NOTE = "Opens a new chat with it pasted in";
  note.textContent = NOTE;
  let hintTimer = 0;
  function hint(text, seconds = 5) {
    clearTimeout(hintTimer);
    note.textContent = text || NOTE;
    root.classList.toggle("hinting", !!text);
    if (text) {
      hintTimer = setTimeout(() => {
        note.textContent = NOTE;
        root.classList.remove("hinting");
      }, seconds * 1000);
    }
  }
  window.wallpaperIslandHint = hint;

  window.wallpaperIslandAsk = (on) => {
    held = !!on;
    root.classList.toggle("asking", held);
    update();
  };

  function setTyping(on) {
    if (on === typing) return;
    typing = on;
    root.classList.toggle("typing", on);
    update();
  }

  /** Copy for claude.ai to paste (it warns about links that carry a prompt). */
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {}
    const scratch = document.createElement("textarea");
    scratch.value = text;
    scratch.style.cssText = "position:fixed;opacity:0";
    document.body.appendChild(scratch);
    scratch.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {}
    scratch.remove();
    return ok;
  }

  async function submit() {
    const q = askInput.value.trim();
    if (!q) return;
    askInput.value = "";
    askInput.blur();
    setTyping(false);
    if (host) {
      post({ islandAction: "ask", prompt: q });
      hint("Opening Claude…", 25);
      return;
    }
    const copied = await copyText(q);
    window.open("https://claude.ai/new", "_blank", "noopener");
    hint(copied ? "Copied. Paste it into Claude with Ctrl+V" : "Couldn't copy it", 8);
  }

  /**
   * Where the field is, in page px, as laid out (not as drawn: the island or the view may still
   * be springing into place, and the box laid over it must land where they come to rest).
   */
  function askRect() {
    const field = $(".ask"), openWidth = parseFloat(getComputedStyle(root).getPropertyValue("--open-w"));
    let x = (window.innerWidth - openWidth) / 2, y = root.offsetTop; // centred, at its own top
    for (let el = field; el && el !== root; el = el.offsetParent) {
      x += el.offsetLeft;
      y += el.offsetTop;
    }
    return { x, y, w: field.offsetWidth, h: field.offsetHeight };
  }

  /** The field was clicked: type into it here, or (relayed: this page can't take the keyboard) ask the host. */
  const SPRING_MS = 600; // the island springing open (island.css)
  let asking = 0;
  function ask(relayed) {
    if (relayed) {
      // Measured once everything has sprung into place, so the box lands right on the field.
      clearTimeout(asking);
      asking = setTimeout(() => {
        if (root.classList.contains("open") && view === "claude") post({ islandAction: "ask", rect: askRect(), theme: "dark" });
      }, Math.max(0, openedAt + SPRING_MS - performance.now()));
      return;
    }
    setTyping(true);
    askInput.focus();
  }
  askOpen.addEventListener("click", () => ask(relayedClick));
  $(".ask-send").addEventListener("click", () => (typing ? submit() : ask(relayedClick)));
  askInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      submit();
    } else if (e.key === "Escape") {
      askInput.value = "";
      askInput.blur();
    }
  });
  askInput.addEventListener("blur", () => askInput.value.trim() || setTyping(false));

  // ------------------------------------------------------------------ start

  document.body.appendChild(root);
  renderMedia();
  renderStats();
  renderCalendar();
  setView(bestView());
  tick();
  setInterval(tick, 1000);
  post({ islandAction: "hello" });

  Wallpaper.island = {
    /** A relayed click at (x, y): true if it landed on the island, so the scene shouldn't get it. */
    click(x, y) {
      const el = document.elementFromPoint(x, y);
      if (!el || !root.contains(el)) return false;
      if (!root.classList.contains("open")) return true;
      if (el.closest(".ask")) ask(true);
      else {
        const button = el.closest("button");
        relayedClick = true;
        try {
          if (button && !button.disabled) button.click();
        } finally {
          relayedClick = false;
        }
      }
      return true;
    },
    /** A relayed pointer at (x, y), or gone (null): open while it's over the island. */
    hover(x, y) {
      const el = x == null ? null : document.elementFromPoint(x, y);
      const over = !!el && root.contains(el);
      setHovering(over);
      const button = over ? el.closest("button") : null;
      for (const b of root.querySelectorAll(".hover")) if (b !== button) b.classList.remove("hover");
      if (button) button.classList.add("hover");
    },
    /** System readings (core/app.js passes on wallpaperStats). */
    stats(data) {
      stats = data && typeof data === "object" ? data : null;
      renderCompact();
      if (root.classList.contains("open")) renderStats();
    },
    contains: (el) => root.contains(el),
  };
})();
