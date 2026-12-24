# elecrow — drive a CrowPanel ESP32-S3 4.2" e-paper from your computer

The board runs a tiny firmware (`firmware/`) that receives finished 400×300 1-bit frames over
Wi-Fi (TCP `crowpanel.local:3333`) or USB serial. Everything is drawn on the computer by the
`eink` Python package: text, images, animations, dashboards, and a living pixel village.

## Setup

**With an AI coding agent (easiest):** plug the board in over USB, then

```bash
git clone https://github.com/vdespeisse/elecrow.git && cd elecrow
codex        # or: claude
```

and say **"set it up"**. The agent follows [`AGENTS.md`](AGENTS.md): installs everything, backs
up the factory firmware, flashes the board, checks the screen with you, and walks you through Wi-Fi.

**By hand** (macOS, Python 3.9+, board on USB; on Linux/Windows see the hints in `AGENTS.md`):

```bash
./setup.sh        # install, back up factory firmware, flash, show "Hello!", join your Wi-Fi
.venv/bin/eink sim                  # watch the village
```

If the screen stays blank after flashing, your board has the other panel controller:
`./setup.sh --variant ssd1683 --no-backup`. Wi-Fi: the board joins the network your computer is
on, using its saved password (2.4 GHz only). New network later: plug it in, `.venv/bin/eink wifi`
(or `eink wifi "Name" --ask`). After Wi-Fi is set, the board only needs power
(any USB charger) and keeps its last image even when unplugged.

## Use

```bash
eink show photo.jpg
eink show animation.gif --loop
eink show frames/ --fps 1
eink show frames.json.gz
eink show my_script.py:make_frames --step 2
eink text "Hello"
eink clear | sleep | ping
```

Dashboards:

```bash
eink config --city Lyon --lang fr               # weather location (Open-Meteo, no key)
eink config --add-calendar "https://…/basic.ics" # optional; pip install -e .[calendar]
eink dash                                       # live clock / weather / agenda, updates every minute
eink dash fleet --every 5                       # sysadmin demo with a simulated fleet
eink dash agents --every 5                      # your Claude Code sessions: needs input / done / working
eink show my_dash.py --every 60                 # your own: any render() -> PIL image
```

Simulation: a tiny pixel civilisation that lives on the panel. Villagers farm, chop, carry, build,
trade, march to war, get wounded and die, each one visible:

```bash
eink sim --seed 42 -v            # village view (default), forever, ~1 frame/s; Ctrl-C to stop
                                 # prints a phone remote URL (same Wi-Fi): give AIDS, genocide on/off
eink sim civ                     # zoomed-out map with dozens of villages
eink sim --preview sim.gif       # 120-frame GIF instead
```

```python
import eink
eink.show("animation.gif", loop=True)
img, draw = eink.canvas(); draw.text((10, 10), "hi", font=eink.load_font(40), fill=0)
eink.show(img)
```

Panel: ~3.5 s full refresh, ~0.8 s partial (≈1.2 fps max for animations). Frames travel
PackBits-compressed, as XOR deltas when smaller, CRC-checked on the board.

A full refresh (the screen flashes black) happens now and then to clear the ghosting that fast
refreshes leave behind: every ~10 min for animations and the sim, hourly for the dashboard
(`--full-every N` to change).

Hardware note: boards ship with either a UC8276C panel (`GxEPD2_420_SE0420NQ04`, default build) or
the SSD1683 the Elecrow docs mention (`pio run -d firmware -e crowpanel42_ssd1683 -t upload`). The
board needs GPIO41 and GPIO7 driven high to power the panel.
