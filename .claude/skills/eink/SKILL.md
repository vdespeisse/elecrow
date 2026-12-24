---
name: eink
description: Render text, images, animations (GIFs, frame folders, JSON frame dumps, Python frame generators), dashboards, simulations or anything visual on the user's CrowPanel ESP32-S3 4.2" e-paper display (400x300, black/white), reachable over Wi-Fi or USB. Use when the user asks to show, display, draw, play, animate, print or put something "on the e-ink", "on the screen", "on the display", "on the crowpanel", or to clear / sleep it.
---

# CrowPanel e-ink display

Hardware: Elecrow CrowPanel ESP32-S3 E-Paper HMI 4.2" — 400x300 px, 1-bit black/white.
Panel controller: UC8276C (GxEPD2_420_SE0420NQ04, default firmware env) or SSD1683 on some batches (env
`crowpanel42_ssd1683`); needs GPIO41 + GPIO7 HIGH. First-time setup: see `AGENTS.md` (`./setup.sh`).
Our firmware (`firmware/`) only receives raw frames; **all rendering happens on the computer** in the
`eink` Python package. Run everything from the repo root; venv `.venv` (CLI: `.venv/bin/eink`).

Transport is auto-selected: **Wi-Fi** `crowpanel.local:3333` if reachable, else **USB** serial
(opening USB RESETS the board, so the first frame is a full refresh). Force: `--host IP`, env `EPD_HOST`, `--usb`.
`eink ping` shows the transport used and the board's Wi-Fi state and IP.

## CLI: `eink show` takes anything

```bash
E=.venv/bin/eink                      # from the repo root
$E show photo.jpg                     # still: dithered, letterboxed (--fit cover|stretch, --no-dither, --invert)
$E show anim.gif --loop               # animation forever (Ctrl-C); --loop 3 = 3 times
$E show frames_dir/                   # folder of images, natural sort
$E show "frames/*.png" --fps 1        # glob; --fps overrides per-frame durations
$E show dump.json[.gz]                # JSON frames: RLE [[v,run],...] or grid rows; 0=black 1=white
$E show gen.py:make_frames --step 2   # call a Python function returning image(s); --step keeps every Nth frame
$E show X --preview /tmp/out.gif      # render what the panel would get, don't send (Read it to check)
$E text "Hello\nworld" [--size 40] [--align left]     # auto-sized if no --size; "-" reads stdin
$E clear | sleep | ping
$E wifi                              # USB only: board joins THIS computer's network with its saved
                                      # password (OS shows the user an allow dialog). $E wifi "SSID" --ask:
                                      # other network, hidden dialog. Never ask for/print the password.
```
Common: `--rotate 180`, `--partial` (fast refresh for a still), `--preview FILE`.
Long animations with `--loop` run until Ctrl-C: start them in the background and tell the user how to stop.

## Python API (custom renders: dashboards, charts, live data)

```python
# run with .venv/bin/python from the repo root
import eink
eink.show("anim.gif", loop=2)                  # anything load() accepts, or a PIL image / list of images
eink.show([img_a, (img_b, 3000)])              # frames with optional per-frame ms

img, d = eink.canvas()                         # 400x300 mode '1', white; fill=0 is black
d.text((10, 10), "Title", font=eink.load_font(36), fill=0)
d.line((10, 55, 390, 55), fill=0, width=2)
with eink.Display() as disp:                   # keep one connection for many updates
    disp.show(img)                             # full refresh (~3.5s, flashes)
    disp.show(img2, partial=True)              # fast (~1s total over Wi-Fi), may ghost
```
`eink.load(spec)` -> `Animation(frames, durations)`; `eink.prepare()` converts to 1-bit, subsamples, merges
duplicate frames; `eink.play(display, anim, loop=, partial=, full_every=)` is the player behind `show`.
Any user script exposing `frames()` / `make_frames()` / `render()` can be shown with `eink show script.py`.
Photos/grayscale: pass an "L"/RGB image, it is dithered. Matplotlib: figsize=(4,3), dpi=100, `--no-dither`.

## Dashboards (layout kit) — `eink.layout`, `eink.data`, `eink dash`

```bash
$E dash                       # built-in home dashboard, live (clock, weather, agenda/month, 24h temps)
$E dash fleet --every 5       # sysadmin demo: status, CPU, memory of 8 SIMULATED machines
$E dash agents --every 5      # this computer's real Claude Code sessions: needs input / done / working
$E dash --once | --preview /tmp/d.png
$E show my_dash.py --every 60 # any file with render() -> PIL image, re-rendered on the minute
$E config --city Lyon --lang fr [--units fahrenheit] [--add-calendar URL_or_ics_path]
```
Config: `~/.config/eink/config.json` (chmod 600; may hold private iCal URLs — never print them in full,
never commit them). Weather: Open-Meteo (no key, cached 10 min). Calendar needs `pip install -e .[calendar]`.

Write a dashboard (template: `eink/dashboards/home.py`):
```python
from eink.layout import Screen, Box
from eink import data
def render():
    s = Screen()
    header, body = s.box.rows(34, "*")           # ints = px, "*"/"2*" = flex, 0.3 = fraction
    s.fill(header); s.text(header.inset(10, 0), "Title", size=20, weight="bold", valign="middle", color=1)
    left, right = body.inset(8).cols("*", 150, gap=10)
    s.text(left, "42", weight="bold", align="center", valign="middle")   # size=None auto-fits
    s.text(right, long_string, size=14, wrap=True)                       # wraps + ellipsis
    # also: s.border/hline/vline(dashed=)/bar(frac)/bars(vals)/sparkline(vals)/month(date)/
    #       icon(box, "sun|moon|cloud|partly|rain|drizzle|snow|storm|fog")/picture(box, pil_img)
    return s.image()
```
Data helpers: `data.weather(lat, lon)` (temp, code, min/max, hourly_temp, hourly_rain, days),
`data.location()`, `data.events(days=7)`, `data.wmo_icon/wmo_label(code)`, `data.long_date(d, lang)`.
Fonts: `layout.font(size, weight)` — Helvetica Neue regular/bold/light/medium/condensed/black on macOS
(DejaVu/Arial fallback elsewhere); `mono=True` Menlo.
- `fleet`: for real machines, replace `fetch_fleet(now)` in `eink/dashboards/fleet.py` (record format in its docstring).
- `agents`: reads `claude agents --json --all`. "done" = finished its turn; a session that ends its turn with a
  plain-text question also shows as done. Subagents, cloud sessions and other computers are not listed.
  Session names are visible on the panel.

Live dashboards need a running process (computer awake); run them in the background and tell the user how to stop.

## Simulations — `eink sim`
`eink sim [village|civ] [--seed N] [--speed TICKS] [--warmup TICKS] [--full-every 600] [-v]` runs an
autonomous world on the panel forever (~1 frame/s; Ctrl-C to stop). `--preview out.gif --frames 120` = GIF.
- `village` (default, `eink/sims/village.py`): zoomed in, 25x18 tiles of 16px, 3 tribes, a few villages.
  Every villager is an individual sprite whose state is visible: idle (standing/sitting, zzz), walking,
  farming (hoe; crops grow furrow -> sprout -> stalk -> ripe), chopping (axe; trees shrink to stumps),
  carrying (sack / logs overhead), building (scaffold -> house), trading, settling, soldier (spear),
  fighting (sparks), wounded (bent with cane and a +, limps home to heal), dead (body, then a grave).
  Children are born, grow up, age and die. Tribes: solid head / hollow head / wide hat; house styles differ.
  War from proximity + tribe temper; villages get captured; far villages of big tribes rebel.
  Couples go into a house (heart above it) and come out with a baby. The infected are white skeletons in a black
  silhouette; both parents and the baby come out infected if either parent was.
  **Phone remote** (`eink/webapp.py`): `eink sim` prints a URL (port 8080, or the next free one; `--web-port N`,
  `--no-web`) for a phone on the same Wi-Fi. "Give AIDS" infects one villager; "Genocide" (on/off) makes the
  largest village wipe out the smallest, then the next; a slider sets the speed (1-15 ticks/frame) and
  "Restart sim" starts a new random world. No password: anyone on the network can use it.
  In code: `world.give_aids()`, `world.set_genocide(bool)`, `world.status()`.
- `civ` (`eink/sims/civ.py`): map scale, 66x50 tiles of 6px, 4 tribes, dozens of villages, empires.
`World(seed).step()` / `.render()` / `.stats()` for both.
Only one program can drive the panel: stop `eink dash` before `eink sim` and vice versa.

## Panel limits — plan around them
- Partial refresh ≈ 0.72s on the panel, ~0.8s per frame end-to-end over Wi-Fi → **max ~1.2 fps**.
  Frames are sent compressed / as deltas automatically (big win on USB, neutral on Wi-Fi).
  Animations authored at 70-100 ms/frame play slower; `--step 2..4` keeps the motion lively.
- A full (flashing) refresh clears the ghosting partial refreshes leave behind. Defaults: every 600 frames
  (~10 min) for `show --loop` and `sim`, hourly for `dash` (`--full-every N`, 0 = never; `--full` = every
  frame). `eink clear` also clears ghosting.
- Pure black/white; grays only via dithering. Thick strokes (>=2px), fonts >= 14px, no emoji.
- Always `--preview` + Read the image before sending anything non-trivial.
- The image persists with power off.

## Troubleshooting
- Phone can't open the remote: allow incoming connections for Python if macOS asks, use the same Wi-Fi (not a
  guest network), and turn off any VPN.
- "No CrowPanel found": not reachable on Wi-Fi and no USB. Check power; `eink ping --usb` if plugged in.
- Only one Wi-Fi client is served at a time; a new connection takes over from the previous one.
  Even `eink ping` does: check for a running `eink` process first.
  Don't run `eink dash` and `eink sim` (or two scripts) at once — they steal the panel from each other.
- Wi-Fi is 2.4 GHz only. If crowpanel.local doesn't resolve, use `--host <ip>`.
- "did not answer" / firmware changes: `.venv/bin/pio run -d firmware -t upload` (USB; add
  `-e crowpanel42_ssd1683` for SSD1683 panels). Close any serial monitor holding the port first.
  Factory backup (made by setup.sh): `backup/factory_8MB.bin` (local only, gitignored).
