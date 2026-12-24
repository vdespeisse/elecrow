# Instructions for AI coding agents (Codex, Claude Code, ...)

This repo drives an **Elecrow CrowPanel ESP32-S3 E-Paper HMI 4.2"** display (400×300, black/white).
A small firmware on the board (`firmware/`, PlatformIO + GxEPD2) receives finished 1-bit frames
over Wi-Fi (TCP port 3333, mDNS `crowpanel.local`) or USB serial. Everything is drawn on the
computer by the `eink` Python package (CLI: `eink`, in the repo's `.venv`).

## "Set it up"

This was built and tested on **macOS**, where `./setup.sh` does everything. On **Linux or Windows**
the same steps apply but details differ: you are expected to adapt them, run things, read the
errors and debug until it works — the way it was first brought up on the Mac. Keep the user posted
in plain words; they may not be technical.

### The steps (what `setup.sh` does on macOS)

1. **Board on USB.** Ask the user to plug it in with a USB-C *data* cable. It shows up as a serial
   port of its CH340 USB chip (USB vendor id `1a86`): `/dev/cu.usbserial-*` on macOS.
2. **Python env.** Python 3.9+: `python3 -m venv .venv`, then
   `.venv/bin/pip install -e '.[calendar]' platformio esptool`.
3. **Back up the factory firmware** (once, a few minutes) so the original demo can be restored:
   `esptool.py --port PORT --baud 921600 read_flash 0 0x800000 backup/factory_8MB.bin`
   (`backup/` is gitignored; never commit it).
4. **Flash:** `pio run -d firmware -e crowpanel42 -t upload --upload-port PORT`. The first build
   downloads the ESP32 toolchain (several minutes): use a long timeout.
5. **Test:** `eink ping --usb`, then `eink text "Hello!" --usb`.
   **Ask the user to look at the screen** — you cannot see it.
   - "Hello!" in black on white → good.
   - Blank, noise or garbled → this board has the other panel controller (SSD1683 instead of
     UC8276C): flash `-e crowpanel42_ssd1683` instead and ask again. If neither works, read
     `firmware/src/main.cpp` and the hardware notes below.
6. **Wi-Fi:** `eink wifi` puts the board on the network this computer is on, with the password the
   computer already saved (macOS shows the user a keychain dialog to allow it); if there is none
   it asks with a hidden prompt or dialog. `eink wifi "Name" --ask` for another network. Success
   prints `wifi=connected ip=...`; then `eink ping` should say `via wifi`.
7. **Demo:** `eink sim` (Ctrl-C to stop; if you start it yourself, run it in the background and
   tell the user how to stop it). After Wi-Fi, the board only needs power (any USB charger).

**The Wi-Fi password:** never ask for it in chat, print it, log it, store it or type it yourself.
It must go from the OS or from the user (hidden prompt/dialog) straight to the board. If the
automatic route fails on this OS, have the user run `eink wifi "Name" --ask` themselves in a terminal.

### Linux / Windows hints (untested — verify and fix as you go)

- **Venv paths:** Windows uses `py -m venv .venv` and `.venv\Scripts\eink`, `.venv\Scripts\pio`
  instead of `.venv/bin/...`. `setup.sh` is bash: on Windows run its steps by hand (or port it).
- **Serial port:** Linux `/dev/ttyUSB0` (user may need `sudo usermod -aG dialout $USER` and a
  re-login, ask before using sudo); Windows `COMx` — the CH340 driver usually installs itself via
  Windows Update, otherwise it comes from the chip maker WCH ("CH341SER"). `eink.display.find_port()`
  looks for vendor id 1a86 on every OS.
- **Wi-Fi detection / saved password** (`eink/wifi.py`): Linux uses `iwgetid`/`nmcli` (reading the
  saved password may need permissions; fall back to `--ask`); Windows uses `netsh wlan`. A hidden
  dialog fallback exists for macOS (osascript) and Linux (zenity); with no terminal and no dialog,
  ask the user to run `eink wifi "Name" --ask` in their own terminal.
- **`crowpanel.local`:** needs mDNS (built in on macOS and Windows 10+, `avahi` on Linux). If it
  doesn't resolve, use `--host <ip>` or `EPD_HOST=<ip>` (the ip is printed by `eink ping --usb`).
- **Fonts:** prefer Helvetica on macOS; DejaVu (Linux) and Arial (Windows) are fallbacks in
  `eink/render.py` / `eink/layout.py`. Add paths there if text looks tiny or pixelated.
- **Firewalls / guest networks** can block the computer from reaching the board even when it says
  connected; USB always works.

## Hardware notes (learned the hard way)

- The panel's controller differs between batches: this repo's main unit is a **UC8276C**
  (`GxEPD2_420_SE0420NQ04`), not the SSD1683 Elecrow's docs describe; both builds exist.
- The board must drive **GPIO41 and GPIO7 HIGH** to power the panel (done in the firmware).
  Pins: SCK 12, MOSI 11, CS 45, DC 46, RST 47, BUSY 48.
- **Opening the USB serial port resets the board** (DTR/RTS), so the first frame after connecting
  over USB is a full refresh. Over Wi-Fi nothing resets.
- Flashing fails with "no more data / port busy" when another program holds the port (a serial
  monitor, or a running `eink` command): stop it and retry.
- Wi-Fi is 2.4 GHz only. Only one client drives the panel at a time; a new one takes over.
- Protocol and commands are documented at the top of `firmware/src/main.cpp`.

## Using it

Full reference: [`.claude/skills/eink/SKILL.md`](.claude/skills/eink/SKILL.md). Read it before
rendering anything. Short version:

```bash
eink text "Hello"              # text, auto-sized
eink show photo.jpg            # image, GIF (--loop), frame folder, script.py:make_frames
eink show X --preview out.png  # render to a file instead (look at it before sending)
eink sim                       # living pixel village (or: eink sim civ); prints a phone remote URL
eink dash                      # clock / weather / agenda (eink config --city ... first)
eink dash fleet | agents       # simulated server fleet / real Claude Code sessions
eink clear | ping
```

- Panel: 400×300, pure black/white, ~1 frame per second at best (partial refresh). Occasional full
  refreshes flash the screen to clear ghosting; that's normal.
- New features: add a module and a CLI subcommand in `eink/` (sims live in `eink/sims/`, each a
  `World(seed)` with `step()`, `render() -> PIL image`, `stats()`), and document it in the skill file.
