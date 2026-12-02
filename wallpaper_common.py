"""What the Linux and Windows launchers share: the options, the settings, and how the monitors'
pages are laid out and linked.

wallpaper.py is the Linux launcher (GTK + WebKit2GTK on X11); on Windows it starts
wallpaper_win.py (WebView2) instead. Both open one page (index.html?scene=...) per monitor and talk
to it the same way: they call the page's window.wallpaper* functions, and the page posts its news
back (core/app.js has the page's side). A launcher's Pond is a Page (below) plus the window that
shows it. dev/layout.js has doors() and Layout in JS, for dev/screens.html (keep the two in step).
"""
import argparse
import functools
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
import urllib.request
from collections import namedtuple
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
if sys.platform == "win32":
    SETTINGS = pathlib.Path(os.environ.get("APPDATA") or pathlib.Path.home() / "AppData/Roaming") / "ascii-koi/settings.json"
else:
    SETTINGS = pathlib.Path.home() / ".config/ascii-koi/settings.json"
POLL_MS = 40
RELOWER_S = 5
# Must match --chat-w / --chat-h in core/chat.css.
CHAT_W, CHAT_H = 640, 136
# Every scenes/<name>.js is a scene.
SCENES = sorted(p.stem for p in (HERE / "scenes").glob("*.js"))
# Scenes whose look follows the clock (they call setTheme by hour); the chat controls
# follow the same hours. Everything else is dark.
CLOCK_THEMED = {"koi", "cats", "cat", "shore", "ocean"}
# When the chat controls go dark-on-light: while the koi pond is milk-white (scenes/koi.js).
LIGHT_HOURS = (8.5, 18)
# Scenes without a chat box (they return chat: false).
NO_CHAT = {"koi", "delta", "cats", "ocean", "tank", "fireflies", "microduck", "plants", "abstract"}
# What the page's scene menu sets (core/menu.js); remembered per monitor.
MENU_KEYS = {"scene", "view", "species", "env", "style", "island"}
# A monitor this much covered by windows pauses its scene; this much slows it to SLOW_FPS.
COVERED_PAUSE, COVERED_SLOW, SLOW_FPS = 0.95, 0.7, 5
COVERAGE_MS = 500
# Monitor edges this close (px) count as touching.
EDGE_SLACK = 2
OPPOSITE = {"l": "r", "r": "l", "t": "b", "b": "t"}
# Pixels per mm outside this range is a made-up EDID size (projectors and some TVs send one).
PXMM_RANGE = (1.2, 10)
# How often linked monitors' animal counts are checked against their group's total.
RECONCILE_MS = 1000
GPU_QUERY = "name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw"

# A monitor in a page's own px (on Linux, a Gdk.Rectangle does the same).
Rect = namedtuple("Rect", "x y width height")


# ------------------------------------------------------------------ options and settings


def scene_list(value):
    names = [n.strip() for n in value.split(",") if n.strip()]
    unknown = [n for n in names if n not in SCENES]
    if not names or unknown:
        raise argparse.ArgumentTypeError(f"choose from: {', '.join(SCENES)}")
    return names


def size_list(value):
    sizes = {}
    for item in value.split(","):
        try:
            index, dims = item.split(":")
            w, h = dims.lower().split("x")
            sizes[int(index)] = (float(w), float(h))
        except ValueError:
            raise argparse.ArgumentTypeError("use MONITOR:WIDTHxHEIGHT in mm, e.g. 1:597x336") from None
    return sizes


def add_options(parser):
    """Every option both launchers take."""
    parser.add_argument("--scene", type=scene_list,
                        help=f"scene, or a comma list (one per monitor): {', '.join(SCENES)} "
                        "(default: the last one picked from the scene menu, else koi)")
    parser.add_argument("--koi", type=int, default=7, help="number of koi (default 7)")
    parser.add_argument("--pads", type=int, default=5, help="number of lily pads (default 5)")
    parser.add_argument("--cats", type=int, default=3, help="number of cats in the cats and shore scenes (default 3)")
    parser.add_argument("--ducks", type=int, default=4, help="number of microducks (default 4)")
    parser.add_argument("--env", choices=["room", "roof", "garden"],
                        help="cats scene environment: room, roof, garden (default room)")
    parser.add_argument("--view", choices=["top", "side"], help="ocean: look down from above or through the water")
    parser.add_argument("--species", choices=["mix", "manta", "whale"], help="ocean: which animals (default mix)")
    parser.add_argument("--style", choices=["silk", "ridges"], help="abstract: dark silk or layered ridges (default silk)")
    parser.add_argument("--fps", type=int, default=24, help="frame cap; lower saves CPU (default 24)")
    parser.add_argument("--monitor", type=int, help="only this monitor index")
    parser.add_argument("--size", type=size_list,
                        help="screen size in mm for monitors that report none or a wrong one, e.g. 1:597x336,0:531x299")
    parser.add_argument("--no-link", action="store_true", help="keep each monitor's scene to itself")
    parser.add_argument("--hour", type=float, help="pin the time of day (0-24) instead of following the clock")
    parser.add_argument("--cycle", type=float, help="run a whole day in this many seconds (preview)")
    parser.add_argument("--ai", choices=["claude", "chatgpt"], default="claude", help="chat box default (default claude)")
    parser.add_argument("--no-chat", action="store_true", help="hide the chat box")
    parser.add_argument("--calendar", metavar="URL",
                        help="Dynamic Island calendar: an iCal (.ics) link or file, remembered from then on; "
                        "'off' forgets it (on Windows, a running Outlook comes first)")
    parser.add_argument("--window", action="store_true", help="show in a normal window instead")
    parser.add_argument("--install", action="store_true", help="add a login autostart entry and exit")


def install_flags(args):
    """The options to start with at login. Without --scene, each monitor starts on what was last
    picked from the scene menu."""
    flags = f"--koi {args.koi} --pads {args.pads} --fps {args.fps} --ai {args.ai}"
    if args.scene:
        flags = f"--scene {','.join(args.scene)} " + flags
    if args.no_chat:
        flags += " --no-chat"
    if args.monitor is not None:
        flags += f" --monitor {args.monitor}"
    if args.size:
        flags += " --size " + ",".join(f"{i}:{w:g}x{h:g}" for i, (w, h) in args.size.items())
    if args.no_link:
        flags += " --no-link"
    return flags


def page_query(args):
    """What every page gets in its URL, from the options."""
    query = {"koi": args.koi, "pads": args.pads, "cats": args.cats, "ducks": args.ducks, "fps": args.fps, "ai": args.ai}
    if args.env:
        query["env"] = args.env
    if args.hour is not None:
        query["hour"] = args.hour
    if args.cycle:
        query["cycle"] = args.cycle
    if args.view:
        query["view"] = args.view
    if args.species:
        query["species"] = args.species
    if args.style:
        query["style"] = args.style
    return query


def remembered(picked, index, args):
    """What the scene menu last picked on monitor `index` (picked: settings' "menu"), less the
    options given on the command line, which win."""
    return {k: v for k, v in picked.get(str(index), {}).items() if k in MENU_KEYS and getattr(args, k, None) is None}


def scenes_for(args, extras):
    """Each monitor's scene: --scene (in turn), else its last menu pick (extras), else koi."""
    if args.scene:
        return [args.scene[n % len(args.scene)] for n in range(len(extras))]
    return [extra.get("scene") if extra.get("scene") in SCENES else "koi" for extra in extras]


def load_settings():
    try:
        return json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {}


def save_settings(values):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({**load_settings(), **values}))


def calendar_link(args):
    """The iCal link for the Dynamic Island: --calendar (remembered), else the remembered one."""
    if args.calendar:
        link = None if args.calendar.lower() == "off" else args.calendar
        save_settings({"calendar": link})
        return link
    return load_settings().get("calendar")


def light_chat(hour):
    """Whether the chat controls are dark-on-light at this hour (for clock-themed scenes)."""
    return LIGHT_HOURS[0] <= hour < LIGHT_HOURS[1]


def nvidia_gpu(nvidia_smi):
    """The first NVIDIA GPU's readings for scenes that show them, from nvidia-smi at that path
    (None without one)."""
    if not nvidia_smi:
        return None
    out = subprocess.run(
        [nvidia_smi, f"--query-gpu={GPU_QUERY}", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=3,
        # Under pythonw on Windows, a console window would flash up every second.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.splitlines()
    if not out:
        return None
    name, *values = [v.strip() for v in out[0].split(",")]

    def num(v):
        try:
            return float(v)
        except ValueError:
            return None

    util, temp, used, total, power = (num(v) for v in values)
    return {
        "name": name, "util": util or 0.0, "temp": temp,
        "memUsed": (used or 0) / 1024, "memTotal": (total or 1) / 1024, "power": power,
    }


# --------------------------------------------------------------- monitors and their doors


def doors(rects):
    """Where monitors (x, y, w, h) touch: for each, a list of (side, other, start, end), side
    being l / r / t / b and start..end the shared stretch along that edge in its own px."""
    found = [[] for _ in rects]
    for i, (ax, ay, aw, ah) in enumerate(rects):
        for j, (bx, by, bw, bh) in enumerate(rects):
            if i == j:
                continue
            across = max(ay, by), min(ay + ah, by + bh)
            down = max(ax, bx), min(ax + aw, bx + bw)
            for side, touches, (lo, hi), origin in (
                ("r", abs(ax + aw - bx) <= EDGE_SLACK, across, ay),
                ("l", abs(bx + bw - ax) <= EDGE_SLACK, across, ay),
                ("b", abs(ay + ah - by) <= EDGE_SLACK, down, ax),
                ("t", abs(by + bh - ay) <= EDGE_SLACK, down, ax),
            ):
                if touches and hi > lo:
                    found[i].append((side, j, lo - origin, hi - origin))
    return found


def components(found):
    """The monitors joined by touching edges (doors() lists), as lists of indices."""
    seen, groups = set(), []
    for start in range(len(found)):
        if start in seen:
            continue
        group, todo = [], [start]
        seen.add(start)
        while todo:
            i = todo.pop()
            group.append(i)
            for _side, j, _start, _end in found[i]:
                if j not in seen:
                    seen.add(j)
                    todo.append(j)
        groups.append(group)
    return groups


def placement(rects, pxmm, group):
    """Where each monitor in a group of touching ones stands on the desk, as (x, y) of its top
    left in mm: the first as laid out, each next one butted against a placed neighbour, lined
    up at the middle of the edge they share (the layout only says which edges touch, and
    monitors of different px per mm can't line up all along one). None if a size is unknown."""
    if not all(pxmm[i] for i in group):
        return None
    found = doors(rects)
    first = group[0]
    at = {first: (rects[first][0] / pxmm[first], rects[first][1] / pxmm[first])}
    todo = [first]
    while todo:
        i = todo.pop(0)
        (ux, uy), p = at[i], pxmm[i]
        for side, j, start, end in found[i]:
            if j in at:
                continue
            q, (x, y, w, h) = pxmm[j], rects[j]
            mid = (start + end) / 2
            if side in "lr":
                vx = ux + rects[i][2] / p if side == "r" else ux - w / q
                vy = uy + mid / p - (rects[i][1] + mid - y) / q
            else:
                vy = uy + rects[i][3] / p if side == "b" else uy - h / q
                vx = ux + mid / p - (rects[i][0] + mid - x) / q
            at[j] = (vx, vy)
            todo.append(j)
    return at


def eyes(rects, pxmm):
    """Where the viewer stands for each monitor (x, y, dist) in its own px, so 3D scenes on
    monitors that touch share one perspective: in front of the middle of them all (on the desk,
    see placement()); None for a monitor on its own (it keeps its own centre)."""
    found = [None] * len(rects)
    for group in components(doors(rects)):
        if len(group) < 2:
            continue
        at = placement(rects, pxmm, group)
        if at:
            boxes = {i: (*at[i], at[i][0] + rects[i][2] / pxmm[i], at[i][1] + rects[i][3] / pxmm[i]) for i in group}
            scale = {i: pxmm[i] for i in group}
        else:
            boxes = {i: (x, y, x + w, y + h) for i, (x, y, w, h) in ((i, rects[i]) for i in group)}
            scale = {i: 1 for i in group}
        x0, y0 = min(b[0] for b in boxes.values()), min(b[1] for b in boxes.values())
        x1, y1 = max(b[2] for b in boxes.values()), max(b[3] for b in boxes.values())
        cx, cy, span = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0)
        # A single monitor's eye is 2.5 times its long side back; here the whole span's.
        for i in group:
            k = scale[i]
            found[i] = ((cx - boxes[i][0]) * k, (cy - boxes[i][1]) * k, 2.5 * span * k)
    return found


def through(side, x, y, here, there, door_here, door_there):
    """(x, y) past pond `here`'s `side` in the other's px, the two butted together at the
    middle of the door (see placement()): what is 1 mm past this edge is 1 mm inside that one."""
    k = there.pxmm / here.pxmm if here.pxmm and there.pxmm else 1
    g, t = here.geometry, there.geometry
    past = {"l": -x, "r": x - g.width, "t": -y, "b": y - g.height}[side] * k
    along = (door_there[0] + door_there[1]) / 2 + ((y if side in "lr" else x) - (door_here[0] + door_here[1]) / 2) * k
    return {"l": (t.width - past, along), "r": (past, along), "t": (along, t.height - past), "b": (along, past)}[side]


def px_per_mm(width, height, size):
    """Px per mm for a monitor `width` x `height` px whose screen is size = (w, h) mm; None if
    unknown or made up. Along the diagonal, so it doesn't matter whether a rotated monitor swaps
    its mm."""
    w_mm, h_mm = size or (0, 0)
    if w_mm <= 0 or h_mm <= 0:
        return None
    pxmm = math.hypot(width, height) / math.hypot(w_mm, h_mm)
    return pxmm if PXMM_RANGE[0] <= pxmm <= PXMM_RANGE[1] else None


def covered(windows, area):
    """How much of area (x0, y0, x1, y1) the windows cover, 0 to 1. windows are (rect, fills its
    monitor) with rect = (x0, y0, x1, y1); one that fills the monitor the area is covers all of it."""
    ax0, ay0, ax1, ay1 = area
    for (x0, y0, x1, y1), fills in windows:
        if fills and ax0 <= (x0 + x1) / 2 < ax1 and ay0 <= (y0 + y1) / 2 < ay1:
            return 1.0
    rects = [rect for rect, _ in windows]
    clipped = [
        (max(x0, ax0), max(y0, ay0), min(x1, ax1), min(y1, ay1)) for x0, y0, x1, y1 in rects
    ]
    clipped = [r for r in clipped if r[0] < r[2] and r[1] < r[3]]
    if not clipped:
        return 0.0
    # Sweep across the distinct x edges; in each strip, merge the covered y spans.
    xs = sorted({x for r in clipped for x in (r[0], r[2])})
    total = 0
    for xa, xb in zip(xs, xs[1:]):
        spans = sorted((r[1], r[3]) for r in clipped if r[0] <= xa and r[2] >= xb)
        length, end = 0, None
        for y0, y1 in spans:
            if end is None or y0 >= end:
                length, end = length + y1 - y0, y1
            elif y1 > end:
                length, end = length + y1 - end, y1
        total += (xb - xa) * length
    return total / ((ax1 - ax0) * (ay1 - ay0))


# ------------------------------------------------------------------- pages and links


class Page:
    """One monitor's page as a launcher sees it: what the page has said about itself, and the
    calls into it. A launcher's Pond adds the window and run_js(script).

    geometry is the monitor in the page's own px (x, y, width, height); pxmm its px per mm, if
    known (the share of a linked group's animals goes by area in mm²).
    """

    def __init__(self, geometry):
        self.geometry = geometry
        self.pxmm = None
        self.sent = None
        self.throttled = None
        self.on_change = None
        self.reset()

    def run_js(self, script):
        raise NotImplementedError

    def reloaded(self):
        """A new page is loading (the scene menu switches scenes that way): it starts at full
        speed again, with no doors and no count until it says it is up."""
        self.throttled = None
        self.reset()
        if self.on_change:
            self.on_change()

    def reset(self):
        """Forget the page: until the new one says it is up, it has no doors and no count."""
        # The scene, whether it takes arrivals, the options that must match a neighbour's
        # (its link key), the sides doors may open on, its animals per monitor by kind, and how
        # many of each it holds now.
        self.scene, self.linkable, self.key, self.sides = None, False, "", ""
        self.population, self.count = {}, None
        self.doors_sent = None

    @staticmethod
    def kinds(value, least):
        """{kind: n} from the page, keeping whole numbers of at least `least`."""
        if not isinstance(value, dict):
            return {}
        return {str(k): n for k, n in value.items() if isinstance(n, int) and not isinstance(n, bool) and n >= least}

    def hear(self, values):
        """The page's own news: it is up, its link terms changed, or its count did."""
        if "ready" in values:
            self.scene, self.linkable = values["ready"], bool(values.get("links"))
            # A throttle sent while the page was still loading went nowhere: send it again.
            self.throttled = None
        if "key" in values:
            self.key = str(values["key"])
        if "sides" in values:
            self.sides = "".join(c for c in str(values["sides"]) if c in OPPOSITE)
        if "population" in values:
            self.population = self.kinds(values["population"], 1)
        if isinstance(values.get("count"), dict):
            self.count = self.kinds(values["count"], 0)
        if self.on_change:
            self.on_change()

    def area(self):
        g = self.geometry
        return g.width * g.height / (self.pxmm ** 2 if self.pxmm else 1)

    def populate(self, n, kind):
        self.run_js(f"window.wallpaperPopulate && wallpaperPopulate({n}, {json.dumps(kind)})")

    def set_doors(self, open_doors, share):
        script = f"window.wallpaperLinks && wallpaperLinks({json.dumps(open_doors)}, {json.dumps(share)})"
        if script != self.doors_sent:
            self.doors_sent = script
            self.run_js(script)

    def arrive(self, side, x, y, data):
        self.run_js(f"window.wallpaperArrive && wallpaperArrive({json.dumps(side)}, {x:.1f}, {y:.1f}, {json.dumps(data)})")

    def throttle(self, covered):
        """Slow or pause the scene while windows cover this much (0 to 1) of the monitor."""
        fps = 0 if covered >= COVERED_PAUSE else SLOW_FPS if covered >= COVERED_SLOW else None
        if fps == self.throttled:
            return
        self.throttled = fps
        self.run_js(f"window.wallpaperThrottle && wallpaperThrottle({'null' if fps is None else fps})")

    def input(self, x, y, active, clicked):
        """The pointer at (x, y) in the page's px; active: it is over the desktop on this monitor."""
        state = (round(x), round(y), active) if active else None
        if state == self.sent and not (clicked and active):
            return
        self.sent = state
        flag = lambda b: "true" if b else "false"  # noqa: E731
        self.run_js(f"window.wallpaperInput && wallpaperInput({x:.0f}, {y:.0f}, {flag(active)}, {flag(clicked and active)})")


class Layout:
    """Joins the monitors' scenes where their edges touch, so an animal can swim from one to the next.

    found is doors() for the ponds (start..end in each pond's own px), or no doors at all to
    keep each monitor's scene to itself.
    """

    def __init__(self, ponds, found):
        self.ponds = ponds
        self.doors = found
        for pond in ponds:
            pond.on_change = self.update

    def receive(self, i, values):
        """What pond i's page posts about itself (it is up, its link terms, its count) or an
        animal leaving through a door; False for anything else (a scene menu pick)."""
        if values.keys() & {"ready", "key", "sides", "population", "count"}:
            self.ponds[i].hear(values)
            return True
        handoff = values.get("handoff")
        if isinstance(handoff, dict):
            side, x, y = handoff.get("side"), handoff.get("x"), handoff.get("y")
            if side in OPPOSITE and isinstance(x, (int, float)) and isinstance(y, (int, float)):
                self.hand_off(i, side, x, y, handoff.get("data"))
            return True
        return False

    def linked(self, i, j):
        a, b = self.ponds[i], self.ponds[j]
        return a.linkable and b.linkable and a.scene == b.scene and a.key == b.key

    def open_doors(self, i):
        """Pond i's doors that are open: to a neighbour with the same scene and look, on a
        side both allow (a side view's sea has no door in its floor)."""
        return [
            (side, j, start, end) for side, j, start, end in self.doors[i]
            if self.linked(i, j) and side in self.ponds[i].sides and OPPOSITE[side] in self.ponds[j].sides
        ]

    def groups(self):
        """The ponds joined by open doors, as lists of indices."""
        return components([self.open_doors(i) for i in range(len(self.ponds))])

    def shares(self):
        """How many animals of each kind each counted pond should hold: its group's total (each
        member's population added up), split by area; in mm² only when every member's size is
        known."""
        shares = {}
        for group in self.groups():
            members = [self.ponds[i] for i in group]
            if not all(p.population for p in members):
                continue
            known = all(p.pxmm for p in members)
            areas = [p.area() if known else p.geometry.width * p.geometry.height for p in members]
            kinds = {k for p in members for k in p.population}
            totals = {k: sum(p.population.get(k, 0) for p in members) for k in kinds}
            for i, a in zip(group, areas):
                shares[i] = {k: n * a / sum(areas) for k, n in totals.items()}
        return shares

    def update(self):
        """Open each page's doors to the neighbours with the same scene and look, and shut the rest;
        each door says how far over its share the neighbour is, by kind."""
        shares = self.shares()

        def surplus(j):
            count = self.ponds[j].count
            if count is None or j not in shares:
                return None
            return {k: round(count.get(k, 0) - share, 3) for k, share in shares[j].items()}

        for i, pond in enumerate(self.ponds):
            pond.set_doors([
                {"side": side, "from": start, "to": end, "surplus": surplus(j)}
                for side, j, start, end in self.open_doors(i)
            ], None if i not in shares else {k: round(v, 3) for k, v in shares[i].items()})

    def reconcile(self):
        """A group short of its total of a kind (or over) gets as many more (or fewer), one at a
        time on whichever pond is then furthest from its share; animals migrating between ponds
        see to the rest."""
        shares = self.shares()
        for group in self.groups():
            if any(i not in shares or self.ponds[i].count is None for i in group):
                continue
            for kind in shares[group[0]]:
                total = sum(self.ponds[i].population.get(kind, 0) for i in group)
                have = sum(self.ponds[i].count.get(kind, 0) for i in group)
                step = -1 if have > total else 1
                for _ in range(abs(have - total)):
                    gap = {i: self.ponds[i].count.get(kind, 0) - shares[i][kind] for i in group}
                    pond = self.ponds[(max if step < 0 else min)(group, key=gap.get)]
                    pond.populate(step, kind)
                    pond.count[kind] = pond.count.get(kind, 0) + step  # until the page reports back
        self.update()
        return True

    def hand_off(self, i, side, x, y, data):
        """Pass what left pond i through `side` at its (x, y) to the neighbour there."""
        along = y if side in "lr" else x
        for door_side, j, start, end in self.open_doors(i):
            if door_side == side and start <= along <= end:
                back = next((s, e) for d, k, s, e in self.doors[j] if d == OPPOSITE[side] and k == i)
                tx, ty = through(side, x, y, self.ponds[i], self.ponds[j], (start, end), back)
                self.ponds[j].arrive(OPPOSITE[side], tx, ty, data)
                # Until both pages report back, so the next door decision sees it moved.
                kind = str(data.get("kind", "all")) if isinstance(data, dict) else "all"
                for k, step in ((i, -1), (j, 1)):
                    count = self.ponds[k].count
                    if count is not None:
                        count[kind] = count.get(kind, 0) + step
                self.update()
                return
        # The door shut on the way (the neighbour switched scenes): send it back.
        self.ponds[i].arrive(side, x, y, data)


# ------------------------------------------------------------- the Dynamic Island's calendar


class Calendar:
    """Upcoming events for the Dynamic Island (window.wallpaperCalendar), from the first of
    `sources` that has any to give: [(name, events(start, end))], where events returns a list of
    {title, start, end, allDay, location} (times in ms since the epoch), or None when it has
    nothing to say (Outlook isn't running, no link was given). Read on a thread of its own every
    minute, since Outlook or the network can take a while to answer."""

    REFRESH_S = 60
    DAYS = 8  # today and the week after it
    MOST = 12

    def __init__(self, sources):
        self.sources = sources
        self.latest = None
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            self.latest = self._read()
            time.sleep(self.REFRESH_S)

    def _read(self):
        now = datetime.now()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=self.DAYS)
        for name, source in self.sources:
            try:
                events = source(start, end)
            except Exception as e:  # keep the wallpaper running whatever a calendar does
                print(f"calendar ({name}): {e}", file=sys.stderr)
                events = None
            if events is not None:
                upcoming = sorted((e for e in events if e["end"] > now.timestamp() * 1000), key=lambda e: e["start"])
                return {"source": name, "events": upcoming[:self.MOST]}
        return {"source": None, "events": []}


class IcsCalendar:
    """Events from an iCal (.ics) link or file: what Google Calendar ("Secret address in iCal
    format") and Outlook on the web (Publish calendar) give. Fetched every REFETCH_S. Repeating
    events need python-dateutil (py -m pip install python-dateutil); without it each shows only
    its first time."""

    REFETCH_S = 15 * 60

    def __init__(self, link):
        self.link = link.replace("webcal://", "https://", 1) if link.startswith("webcal://") else link
        self.parsed, self.fetched = None, 0

    def __call__(self, start, end):
        if self.parsed is None or time.monotonic() - self.fetched > self.REFETCH_S:
            self.fetched = time.monotonic()  # a failed fetch waits as long before the next try
            self.parsed = parse_ics(self._fetch())
        overridden = {(e["UID"][0], ics_time(*e["RECURRENCE-ID"])[0]) for e in self.parsed
                      if "UID" in e and "RECURRENCE-ID" in e}
        events = []
        for event in self.parsed:
            if "DTSTART" not in event or event.get("STATUS", ("",))[0].upper() == "CANCELLED":
                continue
            title = ics_text(event.get("SUMMARY", ("",))[0]) or "(no title)"
            location = ics_text(event.get("LOCATION", ("",))[0])
            uid = event.get("UID", ("",))[0]
            for begin, finish, all_day in ics_occurrences(event, start, end):
                if "RECURRENCE-ID" not in event and (uid, begin) in overridden:
                    continue  # this one was moved or changed: its own VEVENT has it
                events.append({"title": title, "location": location, "allDay": all_day,
                               "start": begin.timestamp() * 1000, "end": finish.timestamp() * 1000})
        return events

    def _fetch(self):
        if re.match(r"https?://", self.link, re.I):
            request = urllib.request.Request(self.link, headers={"User-Agent": "ascii-wallpaper"})
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read().decode("utf-8", "replace")
        return pathlib.Path(self.link).expanduser().read_text(encoding="utf-8", errors="replace")


def parse_ics(text):
    """The VEVENTs in an iCal file, each {NAME: (value, {param: value})}, with EXDATE a list."""
    lines = []
    for raw in text.splitlines():
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]  # a folded line
        else:
            lines.append(raw)
    events, event, inner = [], None, 0
    for line in lines:
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            event, inner = {"EXDATE": []}, 0
        elif event is None:
            continue
        elif upper == "END:VEVENT":
            events.append(event)
            event = None
        elif upper.startswith("BEGIN:"):
            inner += 1  # a VALARM: its SUMMARY isn't the event's
        elif upper.startswith("END:"):
            inner -= 1
        elif not inner:
            head, sep, value = ics_split(line)
            if not sep:
                continue
            name, *rest = head.split(";")
            params = dict(p.split("=", 1) for p in rest if "=" in p)
            params = {k.upper(): v.strip('"') for k, v in params.items()}
            name = name.upper()
            if name == "EXDATE":
                event["EXDATE"] += [(v, params) for v in value.split(",")]
            elif name not in event:
                event[name] = (value, params)
    return events


def ics_split(line):
    """A content line's name;params, ":" and value (a ":" inside a quoted param doesn't count)."""
    quoted = False
    for i, c in enumerate(line):
        if c == '"':
            quoted = not quoted
        elif c == ":" and not quoted:
            return line[:i], ":", line[i + 1:]
    return line, "", ""


def ics_text(value):
    return re.sub(r"\\([\;,nN])", lambda m: " " if m.group(1) in "nN" else m.group(1), value).strip()


@functools.lru_cache(maxsize=64)
def ics_zone(tzid):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tzid)
    except Exception:  # a Windows zone name ("Taipei Standard Time"), or no tz database: local time
        return None


def ics_time(value, params):
    """(the time as a naive local datetime, whether it is a whole day)."""
    value = value.strip()
    if params.get("VALUE") == "DATE" or len(value) == 8:
        return datetime.strptime(value[:8], "%Y%m%d"), True
    moment = datetime.strptime(value.rstrip("Zz")[:15], "%Y%m%dT%H%M%S")
    zone = timezone.utc if value[-1:] in "Zz" else ics_zone(params["TZID"]) if params.get("TZID") else None
    return (moment.replace(tzinfo=zone).astimezone().replace(tzinfo=None) if zone else moment), False


def ics_duration(value):
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    if not m:
        return timedelta()
    sign, weeks, days, hours, minutes, seconds = m.groups()
    length = timedelta(weeks=int(weeks or 0), days=int(days or 0), hours=int(hours or 0),
                       minutes=int(minutes or 0), seconds=int(seconds or 0))
    return -length if sign == "-" else length


def ics_occurrences(event, start, end):
    """(start, end, all day) of each time a VEVENT happens that overlaps start..end."""
    first, all_day = ics_time(*event["DTSTART"])
    if "DTEND" in event:
        length = ics_time(*event["DTEND"])[0] - first
    elif "DURATION" in event:
        length = ics_duration(event["DURATION"][0])
    else:
        length = timedelta(days=1) if all_day else timedelta()
    begins = [first]
    if "RRULE" in event and "RECURRENCE-ID" not in event:
        try:
            from dateutil.rrule import rrulestr
        except ImportError:
            rrulestr = None
        if rrulestr:
            # Every time here is local and naive, so UNTIL must be too.
            rule = re.sub(r"UNTIL=(\d{8}T\d{6})Z",
                          lambda m: "UNTIL=" + ics_time(m.group(1) + "Z", {})[0].strftime("%Y%m%dT%H%M%S"),
                          event["RRULE"][0], flags=re.I)
            skipped = {ics_time(v, p)[0] for v, p in event["EXDATE"]}
            begins = [b for b in rrulestr(rule, dtstart=first).between(start - length, end, inc=True) if b not in skipped]
    for begin in begins:
        if begin < end and begin + max(length, timedelta(minutes=1)) > start:
            yield begin, begin + length, all_day
