# Instructions for AI coding agents (Codex, Claude Code, ...)

This repo drives an **Elecrow CrowPanel ESP32-S3 E-Paper HMI 4.2"** display (400×300, black/white).
A small firmware on the board receives finished 1-bit frames over Wi-Fi or USB; everything is
drawn on the computer by the `eink` Python package (CLI: `.venv/bin/eink`).

## "Set it up"

When the user asks you to set things up, do this in order and tell them what is happening:

1. Ask them to **plug the board into this computer with a USB-C data cable** (if not already).
2. Run **`./setup.sh`** (macOS/Linux) from the repo root. It:
   creates `.venv` and installs the package + PlatformIO + esptool, finds the board's USB port,
   backs up the factory firmware to `backup/factory_8MB.bin` (local only, gitignored), builds and
   flashes `firmware/`, then shows "Hello!" on the screen. The first build downloads toolchains
   (several minutes). Give it a long timeout.
3. **Ask the user to look at the screen.** You cannot see it.
   - Shows "Hello!" → good.
   - Blank, noise or garbled → the board has the other panel controller: run
     `./setup.sh --variant ssd1683 --no-backup` and ask again.
4. **Wi-Fi.** `setup.sh` ends by running `.venv/bin/eink wifi`, which puts the board on the
   network this computer is on, using the password the computer already saved. The OS shows the
   user a dialog to allow that (macOS keychain), or a hidden password dialog if nothing is saved.
   Tell the user to expect it and to answer it. The password goes from the OS straight to the board:
   never ask for it in chat, print it, store it or type it yourself.
   - Another network than this computer's: `.venv/bin/eink wifi "Name" --ask` (dialog for the password).
   - 2.4 GHz networks only. Success prints `wifi=connected ip=...`; check with `.venv/bin/eink ping`
     (should say `via wifi`).
   - New network later (moved house, new router): plug the board in over USB and run `eink wifi` again.
5. After that the board only needs power (any USB charger); the computer talks to it over Wi-Fi
   at `crowpanel.local:3333`. Show a demo: `.venv/bin/eink sim` (Ctrl-C to stop; run it in the
   background if you start it yourself, and tell the user how to stop it).

Problems:
- No USB port found: charge-only cable, or (Linux) user not in the `dialout` group.
- Flash fails with "port busy / no more data": another program holds the port (a serial monitor,
  or an `eink` process). Stop it, re-run.
- `crowpanel.local` not resolving: use `--host <ip>` (from `eink ping --usb`).
- Windows: `setup.sh` doesn't run there. Do the same steps by hand: `py -m venv .venv`,
  `.venv\Scripts\pip install -e .[calendar] platformio esptool`,
  `.venv\Scripts\pio run -d firmware -t upload`, `.venv\Scripts\eink ...`.

## Using it

Full reference: [`.claude/skills/eink/SKILL.md`](.claude/skills/eink/SKILL.md). Read it before
rendering anything. Short version:

```bash
.venv/bin/eink text "Hello"              # text, auto-sized
.venv/bin/eink show photo.jpg            # image, GIF (--loop), frame folder, script.py:make_frames
.venv/bin/eink show X --preview out.png  # render to a file instead (check it before sending)
.venv/bin/eink sim                       # living pixel village (or: eink sim civ)
.venv/bin/eink dash                      # clock / weather / agenda (eink config --city ... first)
.venv/bin/eink clear | ping
```

- Panel: 400×300, pure black/white, ~1 frame per second at best (partial refresh). Occasional full
  refreshes flash the screen to clear ghosting; that's normal.
- Only one program can drive the panel at a time.
- New features: add a module and a CLI subcommand in `eink/` (sims live in `eink/sims/`, each a
  `World(seed)` with `step()`, `render() -> PIL image`, `stats()`), and document it in the skill file.
