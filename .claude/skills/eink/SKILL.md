---
name: eink
description: Render text, images, dashboards or anything visual on the user's CrowPanel ESP32-S3 4.2" e-paper display (400x300, black/white) plugged into the Mac over USB. Use when the user asks to show, display, draw, print or put something "on the e-ink", "on the screen", "on the display", "on the crowpanel", or to clear / sleep it.
---

# CrowPanel e-ink display

Hardware: Elecrow CrowPanel ESP32-S3 E-Paper HMI 4.2" — 400x300 px, 1-bit black/white.
This unit's panel is a UC8276C (GxEPD2_420_SE0420NQ04), NOT the SSD1683 the docs claim; needs GPIO41 + GPIO7 HIGH.
Runs our firmware in `firmware/`, which receives raw frames; **all rendering happens on the Mac** with Pillow.
Two transports, auto-selected by `epd.py`/`EPD()`:
- **Wi-Fi** (preferred): TCP `crowpanel.local:3333`. No reset on connect, so `--partial` is fast (~0.7s).
  Override with `--host IP` or env `EPD_HOST`. Board only needs power, not the Mac.
- **USB** fallback: CH340 serial `/dev/cu.usbserial-*`. Opening the port RESETS the board (first
  frame is a full refresh). Force with `--usb`.
`epd.py ping` shows which transport was used plus the board's Wi-Fi state and IP.

All commands run from the repo root (`/Users/vincentdespeisse/dev/elecrow`) with `.venv/bin/python`.

## Quick commands

```bash
.venv/bin/python epd.py text "Hello\nworld"            # auto-sized, centered
.venv/bin/python epd.py text "..." --size 28 --align left
echo "multi line" | .venv/bin/python epd.py text -
.venv/bin/python epd.py image photo.jpg [--fit cover] [--no-dither]
.venv/bin/python epd.py clear      # full white refresh (also fixes ghosting)
.venv/bin/python epd.py sleep      # panel deep sleep; image stays visible
.venv/bin/python epd.py ping
.venv/bin/python epd.py wifi "SSID"   # USB only; prompts for password -> the USER must run this
                                       # themselves in a real terminal, never ask for/handle the password
.venv/bin/python epd.py wifi --forget
```
Flags: `--partial` (fast ~0.7s refresh, no flashing, may ghost). Over USB each call resets
the board, so the first frame is a full ~3.5s refresh; over Wi-Fi partials are fast per call. For
animations/counters keep ONE `EPD()` open and call `.show(img, partial=True)` repeatedly; do a full
refresh every ~10 partials to clear ghosting.
Other flags: `--rotate 180`, `--preview out.png` (render only; Read the PNG to
check the layout before sending).

## Custom layouts (dashboards, charts, mixed content)

Write a small script that builds a 400x300 PIL image and sends it:

```python
import sys; sys.path.insert(0, "/Users/vincentdespeisse/dev/elecrow")
from PIL import Image, ImageDraw
from epd import EPD, load_font, to_1bit, W, H
img = Image.new("1", (W, H), 1)          # 1 = white, 0 = black
d = ImageDraw.Draw(img)
d.text((10, 10), "Title", font=load_font(36), fill=0)
d.line((10, 55, 390, 55), fill=0, width=2)
EPD().show(img)                           # or img.save("p.png") to preview first
```
Grayscale/photo content: build an "L" image and pass it through `to_1bit()` (Floyd-Steinberg dither).
Matplotlib charts: save to PNG at 400x300 (figsize=(4,3), dpi=100), then `epd.py image chart.png --no-dither`.

## Design tips for e-ink
- Pure black on white, thick strokes (>=2px), fonts >= 14px. No emoji (Helvetica lacks them).
- Fine grays only via dithering; avoid thin anti-aliased text in photos.
- Always preview (`--preview` + Read the PNG) before sending anything non-trivial.

## Troubleshooting
- "No CrowPanel found": Wi-Fi not reachable AND no USB. Check power / `epd.py ping --usb`.
- Wi-Fi only works on 2.4 GHz networks. If crowpanel.local doesn't resolve, use the IP from `ping`.
- "did not answer": firmware missing → `.venv/bin/pio run -d firmware -t upload`.
- Port busy: close any serial monitor (`pio device monitor`) holding the port.
- Ghosting: `epd.py clear`.
