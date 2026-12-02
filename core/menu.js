/**
 * The scene menu: a small button in the bottom-right corner that opens a list of scenes,
 * with the current scene's options (ocean's view and animals, the cats' room) underneath.
 *
 * Picking one reloads the page with the new ?scene= (other params kept). Inside
 * wallpaper.py the page also posts the choice to the host (so it can remember it and
 * show or hide the native chat box). The host relays clicks rather than delivering them,
 * so app.js asks Wallpaper.menu.click(x, y) first; it returns true when the menu took it.
 * Under the scenes, switches for every scene: the Dynamic Island, and (when the host can) hiding
 * the desktop icons. ?menu=0 leaves it out. ?inset=top,right,bottom,left (px) is how much of each screen edge a
 * taskbar covers (wallpaper.py passes it on Windows); the menu keeps clear of it.
 */
(() => {
  "use strict";

  /** Every scene the menu offers. A new scene shows up here once it's listed. */
  const SCENES = [
    { name: "koi", label: "Koi pond" },
    { name: "shore", label: "Koi & cats on the bank" },
    { name: "cats", label: "Cats at play", options: { env: ["room", "roof", "garden"] } },
    { name: "ocean", label: "Mantas & whales", options: { view: ["top", "side"], species: ["mix", "manta", "whale"] } },
    { name: "tank", label: "Goldfish tank" },
    { name: "fireflies", label: "Fireflies" },
    { name: "microduck", label: "Microducks" },
    { name: "delta", label: "DRIC robotics lab" },
    { name: "plants", label: "Staghorn fern" },
    { name: "abstract", label: "MacOS", options: { style: ["silk", "ridges"] } },
  ];

  const params = new URLSearchParams(location.search);
  if (params.get("menu") === "0") return;
  const current = params.get("scene") || "koi";

  const root = document.createElement("div");
  root.id = "menu";
  root.innerHTML = `<div class="panel glass" role="menu"></div><button type="button" class="toggle glass" aria-haspopup="true" aria-expanded="false"></button>`;
  const panel = root.querySelector(".panel");
  const toggle = root.querySelector(".toggle");
  const here = SCENES.find((s) => s.name === current);
  toggle.textContent = `≡ ${here ? here.label : current}`;
  const inset = (params.get("inset") || "").split(",").map(Number);
  if (inset.length === 4 && inset.every((v) => Number.isFinite(v) && v >= 0)) {
    root.style.right = `${16 + inset[1]}px`;
    root.style.bottom = `${16 + inset[2]}px`;
  }

  function go(changes) {
    const next = new URLSearchParams(location.search);
    for (const [k, v] of Object.entries(changes)) next.set(k, v);
    const host = (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.wallpaper) || window.wallpaperHost;
    if (host) host.postMessage(JSON.stringify(Object.fromEntries(next)));
    location.search = next.toString();
  }

  for (const s of SCENES) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "scene" + (s.name === current ? " on" : "");
    row.innerHTML = `<span class="mark">${s.name === current ? "●" : "○"}</span>${s.label}<span class="name">${s.name}</span>`;
    row.addEventListener("click", () => (s.name === current ? setOpen(false) : go({ scene: s.name })));
    panel.appendChild(row);
    if (s.name !== current || !s.options) continue;
    for (const [key, values] of Object.entries(s.options)) {
      const chips = document.createElement("div");
      chips.className = "options";
      const on = values.includes(params.get(key)) ? params.get(key) : values[0];
      for (const v of values) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "chip" + (v === on ? " on" : "");
        chip.textContent = v;
        chip.addEventListener("click", () => (v === on ? setOpen(false) : go({ [key]: v })));
        chips.appendChild(chip);
      }
      panel.appendChild(chips);
    }
  }

  // Switches that hold for every scene.
  const rule = document.createElement("div");
  rule.className = "rule";
  panel.appendChild(rule);
  const islandOn = params.get("island") === "1";
  const island = document.createElement("button");
  island.type = "button";
  island.className = "scene setting" + (islandOn ? " on" : "");
  island.setAttribute("role", "menuitemcheckbox");
  island.setAttribute("aria-checked", String(islandOn));
  island.innerHTML = `<span class="mark">${islandOn ? "●" : "○"}</span>Dynamic Island<span class="name">${islandOn ? "on" : "off"}</span>`;
  island.addEventListener("click", () => go({ island: islandOn ? "0" : "1" }));
  panel.appendChild(island);

  // Hiding the desktop icons is the host's to do (wallpaper.py on Windows): the switch shows up
  // once the host says whether they're hidden, through window.wallpaperDesktopIcons(hidden).
  const icons = document.createElement("button");
  icons.type = "button";
  icons.className = "scene setting";
  icons.setAttribute("role", "menuitemcheckbox");
  icons.hidden = true;
  let iconsHidden = false;
  function showIcons(hidden) {
    iconsHidden = !!hidden;
    icons.hidden = false;
    icons.classList.toggle("on", iconsHidden);
    icons.setAttribute("aria-checked", String(iconsHidden));
    icons.innerHTML = `<span class="mark">${iconsHidden ? "●" : "○"}</span>Hide desktop icons<span class="name">${iconsHidden ? "on" : "off"}</span>`;
  }
  window.wallpaperDesktopIcons = showIcons;
  icons.addEventListener("click", () => {
    const host = (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.wallpaper) || window.wallpaperHost;
    showIcons(!iconsHidden);
    if (host) host.postMessage(JSON.stringify({ hideIcons: iconsHidden }));
  });
  panel.appendChild(icons);

  let open = false;
  function setOpen(value) {
    open = value;
    root.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
  }
  toggle.addEventListener("click", () => setOpen(!open));
  window.addEventListener("keydown", (e) => e.key === "Escape" && setOpen(false));
  // A real click outside closes it (app.js skips clicks that land on the menu itself).
  window.addEventListener("pointerdown", (e) => open && !root.contains(e.target) && setOpen(false));

  document.body.appendChild(root);

  Wallpaper.menu = {
    /** A relayed click at (x, y): true if the menu handled it, so the scene shouldn't. */
    click(x, y) {
      const el = document.elementFromPoint(x, y);
      if (el && root.contains(el)) {
        const button = el.closest("button");
        if (button) button.click();
        return true;
      }
      if (open) {
        setOpen(false);
        return true;
      }
      return false;
    },
    /** A relayed pointer at (x, y), or gone (null): light up what it's over, like :hover. */
    hover(x, y) {
      const el = x == null ? null : document.elementFromPoint(x, y);
      const over = el && root.contains(el) ? el.closest("button") : null;
      for (const b of root.querySelectorAll(".hover")) if (b !== over) b.classList.remove("hover");
      if (over) over.classList.add("hover");
      root.classList.toggle("near", !!over);
    },
  };
})();
