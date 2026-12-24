#!/usr/bin/env bash
# One-shot setup for the CrowPanel ESP32-S3 4.2" e-paper. Tested on macOS (Linux/Windows: see AGENTS.md).
# Plug the board in over USB first. Safe to re-run.
#
#   ./setup.sh                    install, back up factory firmware, flash, test
#   ./setup.sh --variant ssd1683  flash the SSD1683 build (if the default leaves the screen blank)
#   ./setup.sh --no-backup        skip the factory-firmware backup
#   ./setup.sh --no-flash         only install the Python tools
#   ./setup.sh --no-wifi          don't put the board on this computer's Wi-Fi
set -euo pipefail
cd "$(dirname "$0")"

ENV=crowpanel42
BACKUP=1
FLASH=1
WIFI=1
for arg in "$@"; do
  case "$arg" in
    --variant) ;;
    ssd1683|--variant=ssd1683) ENV=crowpanel42_ssd1683 ;;
    uc8276c|--variant=uc8276c) ENV=crowpanel42 ;;
    --no-backup) BACKUP=0 ;;
    --no-flash) FLASH=0; BACKUP=0; WIFI=0 ;;
    --no-wifi) WIFI=0 ;;
    -h|--help) sed -n 2,10p "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

step "Python environment"
PY=$(command -v python3 || true)
[ -n "$PY" ] || { echo "python3 not found: install Python 3.9+ first." >&2; exit 1; }
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "Python 3.9+ required." >&2; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e '.[calendar]' platformio esptool
echo "ok: .venv ready (CLI: .venv/bin/eink)"

[ "$FLASH" = 1 ] || { echo; echo "Python tools installed; skipped flashing."; exit 0; }

step "Finding the board on USB"
PORT=$(.venv/bin/python -c 'from eink.display import find_port; print(find_port())' 2>/dev/null || true)
if [ -z "$PORT" ]; then
  echo "No board found on USB. Plug it in with a data USB-C cable (not charge-only) and re-run." >&2
  [ "$(uname)" = Linux ] && echo "On Linux you may need: sudo usermod -aG dialout \$USER (then log out/in)." >&2
  exit 1
fi
echo "ok: $PORT"

if [ "$BACKUP" = 1 ] && [ ! -f backup/factory_8MB.bin ]; then
  step "Backing up the factory firmware (8 MB, a few minutes) -> backup/factory_8MB.bin"
  mkdir -p backup
  .venv/bin/esptool.py --port "$PORT" --baud 921600 read_flash 0 0x800000 backup/factory_8MB.bin.part \
    && mv backup/factory_8MB.bin.part backup/factory_8MB.bin
  echo "ok: restore it any time with: .venv/bin/esptool.py --port $PORT write_flash 0 backup/factory_8MB.bin"
fi

step "Building and flashing the firmware ($ENV; the first build downloads toolchains, ~2-5 min)"
.venv/bin/pio run -d firmware -e "$ENV" -t upload --upload-port "$PORT"

step "Testing"
sleep 6
.venv/bin/eink ping --usb
.venv/bin/eink text "Hello!" --usb
echo 'The screen should now say "Hello!" (blank or garbled: ./setup.sh --variant ssd1683 --no-backup).'

WIFI_OK=0
if [ "$WIFI" = 1 ]; then
  step "Wi-Fi: putting the board on this computer's network"
  echo "Your computer may ask you to allow access to the saved Wi-Fi password (or to type it)."
  if .venv/bin/eink wifi; then WIFI_OK=1; fi
fi

if [ "$WIFI_OK" = 1 ]; then
  echo
  echo "Done. Unplug the board and power it from any USB charger: it works over Wi-Fi now."
else
  echo
  echo "Done, without Wi-Fi. To add it later (2.4 GHz networks only):"
  echo "    .venv/bin/eink wifi            # this computer's network, saved password"
  echo "    .venv/bin/eink wifi \"Name\" --ask   # another network, type the password"
fi
echo "Try: .venv/bin/eink sim"
