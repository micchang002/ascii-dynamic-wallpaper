# ascii wallpaper

Animated desktop wallpapers drawn in ASCII characters (and one painted scene, `abstract`).
Inspired by [stackedlol/ascii-sharks](https://github.com/stackedlol/ascii-sharks).

| Scene | What it shows |
|-------|---------------|
| `koi` | A koi pond that follows the clock (dark at night, milk-white by day). Click to feed the fish. No chat box. |
| `delta` | The DRIC logo on black, with colours that change through the day. A UR5 arm on a rail swaps the letters around; click a letter to swap it yourself. A live CPU/GPU monitor sits in the top-right. |
| `cats` | Playful ASCII cats across 3 selectable scenes (Living Room, Rooftop, Garden). Configure the number of cats (`--cats 3` or `?cats=3`), play with laser pointer and toys (yarn ball, wind-up mouse, treats), pet them to make them purr, and watch them leave paw prints on your desktop. Cats are drawn at koi scale with 22 poses (loaf, lying on the side, curled asleep, grooming, stretching, belly-up…); open `?scene=cats&pose=all` to see them all. No chat box. |
| `shore` | The koi pond and its grassy bank, all seen from above, with stones, reeds and cats (`--cats 3`). The cats watch koi that swim up to the bank, creep after them and swat at the water; the koi scatter, and sometimes one splashes the cat back. Cats also come to the edge to drink. Click the water to feed the koi (they crowd the bank, and the cats notice), click the bank to call a cat, rest the cursor on a cat to pet it. It also has a glass chat box that sends your prompt to Claude or ChatGPT. |
| `ocean` | Manta rays and humpback whales over a school of fish, drawn as small 3D bodies. Seen from above (`--view top`) or through the water from below (`--view side`); `--species mix`, `manta` or `whale` (whales bring a calf). Switch from the scene menu or with keys V / S (H shows a small switcher in the top-left). Mantas somersault through plankton you click into the water; whales rise to blow. Follows the clock. |
| `tank` | A goldfish aquarium: ryukin, oranda, black telescope-eye, ranchu, comet and shubunkin with flowing see-through tails. Click to sprinkle flakes; rest the cursor on the glass and the fish come to look at you. The lamp turns off at night. |
| `fireflies` | Fireflies over a meadow and a moonlit pond. They start out blinking at random and, over a minute, fall into step until the whole field flashes together (`?sync=60` sets how long). Click to flash a lantern and they answer in a spreading ring. |
| `microduck` | Little two-legged robot ducks (after Pollen Robotics' Microduck: loaf-shaped head with one camera eye, a flat bill that drops open, black servo neck and legs, chunky two-tone feet) in a playroom, in cream, sky, lavender and graphite. They waddle about, look at you, sit and doze, dance, chat in their own voices, roller-skate (and wipe out, then get back up), carry toys to the basket in their beaks, kick a ball around, recharge at the dock, and sometimes race. Move the cursor and they chase it like a laser dot; rest it on a duck to pet it; click a duck to boop it, anywhere else to drop a toy. `--ducks 4` or `?ducks=4`; open `?scene=microduck&pose=all` to see every colourway from several angles. |
| `plants` | A staghorn fern on a curving tree branch. It sprouts at dawn, grows into a big plant through the day, wilts after sunset and drops its dead fronds before the next dawn, then starts again. Small birds hop around the branches and sleep there at night. Click to blow a gust of wind and scare off nearby birds. |
| `abstract` | Painted, not ASCII: soft abstract wallpapers that keep moving. `--style silk`: dark satin sheets edged with thin lines of light, rippling slowly while a sheen slides along them. `--style ridges`: pink-to-violet ridges falling into a misty valley, swaying as the mist drifts; pale by day, warm at dawn and dusk, deep indigo at night. No chat box. |

## Install (Linux)

You need Linux with X11 (Ubuntu GNOME works out of the box). Wayland isn't supported.

```sh
git clone https://github.com/micchang002/ascii-dynamic-wallpaper.git
cd ascii-dynamic-wallpaper
sudo apt install python3-gi gir1.2-webkit2-4.1   # usually already installed on Ubuntu
./wallpaper.py
```

To start it automatically when you log in:

```sh
./wallpaper.py --scene delta --install
```

To stop it, press Ctrl+C or run `pkill -f wallpaper.py`.

You don't need any extra packages for the system monitor. It reads `/proc` and uses `nvidia-smi` if you have an NVIDIA GPU; without one, the GPU rows are just left empty.

## Install (Windows)

You need Windows 10 or 11 and [Python 3](https://www.python.org/downloads/windows/); its installer also adds the `py` command used below. The scenes are drawn with Microsoft Edge WebView2, which comes with Windows 11; on Windows 10, [install the runtime](https://developer.microsoft.com/microsoft-edge/webview2/) if it's missing.

In PowerShell (without Git, download the repository as a ZIP from GitHub and unpack it instead of cloning):

```powershell
git clone https://github.com/micchang002/ascii-dynamic-wallpaper.git
cd ascii-dynamic-wallpaper
py -m pip install pywebview
py wallpaper.py
```

It takes the same options as on Linux (below), so write `py wallpaper.py` wherever this page says `./wallpaper.py`. Monitors are numbered from 0, left to right. To start it automatically when you log in:

```powershell
py wallpaper.py --scene delta --install
```

`--uninstall` removes that again. To stop it, press Ctrl+C or run `py wallpaper.py --stop`. Only one runs at a time: starting it again replaces the one that's running. When it has no console to print to (at login), it writes to `%LOCALAPPDATA%\ascii-koi\wallpaper.log`.

The system monitor reads Windows' own counters, and `nvidia-smi` if you have an NVIDIA GPU. Windows has no load average, so LOAD shows busy cores averaged over 1, 5 and 15 minutes, and there's no CPU temperature.

### Windows with Lively Wallpaper

If you'd rather not install Python, you can show a scene with [Lively Wallpaper](https://www.rocksdanister.com/lively/) instead. Add a wallpaper in Lively and give it the page's address, for example `file:///C:/path/to/ascii-dynamic-wallpaper/index.html?scene=koi` (or `?scene=delta`, `?scene=plants`, or any other scene). Lively runs the page on its own, without `wallpaper.py`, so you don't get the system monitor, animals crossing between monitors, or the options above other than those you can put in the address (such as `?fps=15` or `?cats=3`).

### macOS

Open `index.html?scene=koi`, `index.html?scene=delta` or `index.html?scene=plants` in [Plash](https://sindresorhus.com/plash).
The system monitor only works with `wallpaper.py`.

## Options

```sh
./wallpaper.py --scene cats         # cats scene (or delta, koi, shore, ocean, tank, fireflies)
./wallpaper.py --scene shore --cats 2 # koi pond with 2 cats on the bank
./wallpaper.py --scene cats --cats 5 --env room # 5 cats in living room (or roof, garden)
./wallpaper.py --scene microduck --ducks 6 # six robot ducks
./wallpaper.py --scene ocean --view side --species whale # whales seen through the water
./wallpaper.py --scene abstract --style ridges # painted ridges (or silk)
./wallpaper.py --scene delta,koi    # one scene per monitor
./wallpaper.py --size 1:597x336     # monitor 1's screen size in mm, if it reports a wrong one
./wallpaper.py --no-link            # koi stay on their own monitor
./wallpaper.py --window             # preview in a normal window
./wallpaper.py --fps 15             # use less CPU (default 24)
./wallpaper.py --cycle 120          # play a whole day in 2 minutes
./wallpaper.py --ai chatgpt         # shore's chat box opens ChatGPT instead of Claude
./wallpaper.py --no-chat            # hide the chat box
./wallpaper.py --calendar URL       # Dynamic Island calendar from an iCal link (remembered)
```

To try a scene in a browser, open `index.html?scene=delta`.

### Dynamic Island

The scene menu has a **Dynamic Island** switch (or add `?island=1`): a black pill at the top centre of the screen. It works over any scene. Closed, it shows what's playing, your next meeting once it's less than an hour away, or the CPU. Rest the pointer on it and it springs open, with four views (pick one with the buttons at the top):

- **Now playing**: the song or video that Windows' media controls show (Spotify, a browser tab, Media Player and others), with its cover art and progress, plus previous, play/pause and next.
- **System**: CPU, GPU and memory, uptime, load and temperature, from the same readings as the system monitor.
- **Calendar**: your next three events this week. It reads classic Outlook's calendar while Outlook is running, including your work account and repeating meetings; it never starts Outlook itself, and the new Outlook can't be read. Otherwise it reads an iCal link, such as Google Calendar's *secret address in iCal format* or the ICS link from Outlook on the web's *Publish calendar*. Give the link once and it's remembered: `py wallpaper.py --calendar "https://..."`. Use `--calendar off` to forget it.
- **Ask Claude** (the orange star): type your prompt straight away. Enter opens a new Claude chat with it pasted in, like the chat box; Esc or clicking elsewhere puts it away.

Now playing, Calendar and Ask Claude need `wallpaper.py` on Windows, plus a few packages:

```powershell
py -m pip install winrt-Windows.Media.Control winrt-Windows.Storage.Streams pywin32 python-dateutil tzdata
```

The first two read now playing; pywin32 reads Outlook; python-dateutil repeats events from an iCal link; tzdata gives Windows the time zones that iCal links name. On Linux only the System view works so far. In a plain browser, Ask Claude copies your prompt and opens claude.ai.

### Scene menu

Click `≡` in the bottom-right corner to switch scenes (and options such as ocean's view and animals, or the cats' room). With `wallpaper.py`, each monitor remembers what you last picked and starts on it next time, unless you pass `--scene`. Add `?menu=0` to hide the button.

On Windows the menu also has **Hide desktop icons**, for a clean desktop with only the wallpaper. It's remembered, and the icons come back as soon as the wallpaper stops. Right-clicking the desktop still works while they're hidden. If you turned the icons off in Windows itself (right-click the desktop, View, Show desktop icons), that setting stays as it is.

### Multiple monitors

`wallpaper.py` lays the monitors out as in your display settings, offsets included. Each monitor's size in mm comes from the monitor itself (EDID), so glyphs and animals are the same physical size on all of them, even when their resolutions differ. Where two monitors touch, animals swim from one to the next through the shared part of the edge, as if the monitors stood butted together at the middle of that edge: what is 1 mm past one edge is 1 mm inside the other. Koi, tank and ocean all do this. Koi treat the rest of the edge as a wall. The tank and the sea run on past it, so fish, mantas and whales swim off and in there as before. The tank links side by side only. The ocean also links up and down when seen from above, but only side by side in its side view. Monitors only link when they run the same scene with the same options (for example ocean's view and animals). The 3D scenes on touching monitors share one perspective, so a whale halfway across is drawn alike on both.

Linked monitors share one count for each kind of animal: together they hold the per-monitor number (`--koi`, the tank's fish, the ocean's mantas and whales) for every monitor, split by screen area, and each monitor stays within about one of its share. Animals cross only from the fuller side, and an over-full monitor sends one at a time towards the door. A whale cow takes her calf along. When a monitor joins or leaves (say you switch it to another scene), the others make up the difference: a koi rises from the deep or sinks out of sight, and fish, mantas and whales swim in or off through an edge with no neighbour. If a monitor reports no size or a wrong one, `wallpaper.py` prints a hint, and that monitor keeps the old screen-relative sizes until you give it one with `--size`.

To try it without that many monitors, serve the repo (`python3 -m http.server`) and open `http://localhost:8000/dev/screens.html`. It shows several monitors in one tab, drawn to scale, each labelled with what it holds and its share. Set them up with `?layout=1920x1080+0+0@3.62,2560x1440+1920+300@4.29` (size+x+y@px per mm, one per monitor) and pick a scene with `&scene=tank` or `&scene=ocean&view=side`.

## Good to know

- Your desktop icons stay visible and clickable on top of the wallpaper.
- With Claude, the chat box copies your prompt and pastes it into a new chat for you. It doesn't send it, so you can check it first.
- Scenes run at 24 fps by default, in the browser too (`?fps=30` to change it). Each monitor uses about a third of a CPU core at 1440p; use `--fps 15` if that's too much.
- With `wallpaper.py`, a monitor that's at least 70% covered by windows drops to 5 fps, and one with a maximized or fullscreen window (or 95% covered) pauses until it shows again. Minimized windows and other workspaces (virtual desktops on Windows) don't count.

## Adding your own scene

Create `scenes/<name>.js`, then run it with `./wallpaper.py --scene <name>`. To list it in the scene menu, add it to `SCENES` in `core/menu.js`.

```js
Wallpaper.scene("name", ({ grid }) => ({
  resize() {},                 // the screen size changed
  step(dt, t) {},              // update your animation
  draw(t) {                    // draw this frame
    grid.text(2, 2, "hello", Wallpaper.style(255, 255, 255, 1));
  },
  click(x, y) {},              // optional
}));
```

`scenes/koi.js`, `scenes/delta.js` and `scenes/plants.js` are full examples. A scene that paints the canvas itself instead of filling the grid returns `paint(ctx, W, H, t, dt)` in place of `draw` (see `scenes/abstract.js`). The shared code is in `core/`:

| File | What it does |
|------|--------------|
| `grid.js` | The character grid |
| `shapes.js` | Shape helpers |
| `menu.js` | The scene menu (bottom-right) |
| `solid.js` | Small 3D bodies drawn as ASCII (z-buffer, rims, spine chains); used by ocean and tank |
| `app.js` | The frame loop, mouse input, and the doors between monitors (`links`, `arrive`) |

The launchers are `wallpaper.py` (Linux, and what you run on Windows too), `wallpaper_win.py` (Windows) and `wallpaper_common.py` (what both share: the options, the settings, and how monitors link).
