#!/usr/bin/env python3
"""Drive the CrowPanel ESP32-S3 4.2" e-paper (400x300) from the Mac over USB serial.

Usage:
  epd.py text "Hello world" [--size 48] [--align center|left]
  epd.py image photo.jpg [--fit contain|cover] [--no-dither]
  epd.py clear | sleep | ping
  epd.py wifi "SSID"        (over USB; prompts for the password, stores it on the board)
  epd.py wifi --forget      (erase Wi-Fi credentials)
Common flags: --partial (fast refresh, may ghost), --rotate 180,
              --preview out.png (render only, don't send)
Transport: Wi-Fi (crowpanel.local:3333) if reachable, else USB serial. Force with
           --usb, --host HOST[:PORT] or env EPD_HOST.

As a library:  from epd import EPD, render_text;  EPD().show(render_text("hi"))
"""
import argparse
import glob
import os
import socket
import sys
import threading
import time

from PIL import Image, ImageDraw, ImageFont, ImageOps

W, H = 400, 300
FRAME = W * H // 8
BAUD = 115200
DEFAULT_HOST = "crowpanel.local"
TCP_PORT = 3333
FONT_CANDIDATES = [
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/SFNS.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
]


def find_port():
    ports = sorted(glob.glob("/dev/cu.usbserial-*") + glob.glob("/dev/cu.wchusbserial*"))
    if not ports:
        sys.exit("No CrowPanel found (looked for /dev/cu.usbserial-*). Is it plugged in?")
    return ports[0]


def load_font(size):
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


# ---------- rendering ----------

def to_1bit(img, dither=True, fit="contain"):
    """Any PIL image -> 400x300 mode '1' image (white background)."""
    img = ImageOps.exif_transpose(img).convert("L")
    if img.size != (W, H):
        if fit == "cover":
            img = ImageOps.fit(img, (W, H), Image.LANCZOS)
        else:
            img.thumbnail((W, H), Image.LANCZOS)
            canvas = Image.new("L", (W, H), 255)
            canvas.paste(img, ((W - img.width) // 2, (H - img.height) // 2))
            img = canvas
    if dither:
        return img.convert("1")  # Floyd-Steinberg
    return img.point(lambda p: 255 if p > 128 else 0, mode="1")


def wrap(draw, text, font, max_w):
    lines = []
    for para in text.split("\n"):
        words, cur = para.split(" "), ""
        for w in words:
            trial = (cur + " " + w).strip()
            if draw.textlength(trial, font=font) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def render_text(text, size=None, align="center", margin=16):
    """Render text; if size is None, pick the largest size that fits."""
    img = Image.new("1", (W, H), 1)
    d = ImageDraw.Draw(img)
    sizes = [size] if size else range(120, 9, -2)
    for s in sizes:
        font = load_font(s)
        lines = wrap(d, text, font, W - 2 * margin)
        lh = int(s * 1.2)
        if len(lines) * lh <= H - 2 * margin or size:
            break
    y = (H - len(lines) * lh) // 2 if align == "center" else margin
    for line in lines:
        lw = d.textlength(line, font=font)
        x = (W - lw) / 2 if align == "center" else margin
        d.text((x, y), line, font=font, fill=0)
        y += lh
    return img


def pack(img):
    """mode '1' 400x300 -> 15000 bytes, MSB first, 1 = black."""
    assert img.size == (W, H), img.size
    raw = ImageOps.invert(img.convert("L")).convert("1").tobytes()  # PIL '1': bit set = white -> invert
    assert len(raw) == FRAME
    return raw


# ---------- transport ----------

class _Serial:
    name = "usb"

    def __init__(self, port=None):
        import serial
        self.ser = serial.Serial()
        self.ser.port = port or find_port()
        self.ser.baudrate = BAUD
        self.ser.timeout = 0.2
        self.ser.dtr = False  # macOS still toggles them on open, which resets the board
        self.ser.rts = False
        self.ser.open()
        self.where = self.ser.port

    def write(self, data):
        self.ser.write(data)
        self.ser.flush()

    def readline(self):
        return self.ser.readline()

    def drain(self):
        self.ser.reset_input_buffer()

    def close(self):
        self.ser.close()


class _TCP:
    name = "wifi"

    def __init__(self, host, port=TCP_PORT, timeout=3):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(0.2)
        self.buf = b""
        self.where = f"{host}:{port}"

    def write(self, data):
        self.sock.sendall(data)

    def readline(self):
        while b"\n" not in self.buf:
            try:
                chunk = self.sock.recv(1024)
            except socket.timeout:
                return b""
            if not chunk:
                raise ConnectionError("display closed the connection")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line + b"\n"

    def drain(self):
        self.buf = b""

    def close(self):
        self.sock.close()


def _resolve(host, timeout):
    """getaddrinfo with a timeout (mDNS lookups can hang for seconds when the board is off)."""
    out = []

    def lookup():
        try:
            out.append(socket.gethostbyname(host))
        except OSError:
            pass

    t = threading.Thread(target=lookup, daemon=True)
    t.start()
    t.join(timeout)
    return out[0] if out else None


def connect(host=None, usb=False, port=None):
    if usb:
        return _Serial(port)
    host = host or os.environ.get("EPD_HOST")
    explicit = bool(host)
    host = host or DEFAULT_HOST
    h, _, p = host.partition(":")
    try:
        ip = _resolve(h, 2.0 if not explicit else 5.0)
        if ip:
            return _TCP(ip, int(p or TCP_PORT))
    except OSError:
        pass
    if explicit:
        sys.exit(f"Could not reach the display at {host}")
    return _Serial(port)


class EPD:
    """Connection to the display. EPD() picks Wi-Fi if reachable, else USB."""

    def __init__(self, port=None, host=None, usb=False):
        self.t = connect(host, usb, port)
        self.info = ""
        self._sync()

    @property
    def transport(self):
        return f"{self.t.name} ({self.t.where})"

    def _sync(self):
        # Over USB the board resets when the port opens; wait until it answers a ping.
        deadline = time.time() + 8
        while time.time() < deadline:
            self.t.drain()
            self._send(b"?", b"")
            if self._reply(1.0).startswith("OK"):
                return
        raise RuntimeError("Display did not answer (is the epd firmware flashed?)")

    def _send(self, mode, payload):
        chk = 0
        for b in payload:
            chk ^= b
        n = len(payload)
        self.t.write(b"EPD" + mode + bytes([n & 0xFF, n >> 8]) + payload + bytes([chk]))

    def _reply(self, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self.t.readline().decode(errors="replace").strip()
            if line.startswith("INFO"):
                self.info = line[5:]
            if line.startswith(("OK", "ERR")):
                return line
        return "ERR timeout"

    def cmd(self, mode, payload=b"", timeout=20):
        self._send(mode, payload)
        r = self._reply(timeout)
        if not r.startswith("OK"):
            raise RuntimeError(r + (f" [{self.info}]" if self.info else ""))
        return r

    def show(self, img, partial=False, rotate=0):
        if rotate:
            img = img.rotate(rotate, expand=True)
        if img.mode != "1" or img.size != (W, H):
            img = to_1bit(img)
        return self.cmd(b"P" if partial else b"F", pack(img))

    def clear(self):
        return self.cmd(b"C")

    def sleep(self):
        return self.cmd(b"S")

    def ping(self):
        self.cmd(b"?")
        return self.info

    def set_wifi(self, ssid, password):
        payload = f"{ssid}\n{password}".encode() if ssid else b""
        self.cmd(b"W", payload, timeout=25)
        return self.info

    def close(self):
        self.t.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["text", "image", "clear", "sleep", "ping", "wifi"])
    ap.add_argument("arg", nargs="?", help="text (use - for stdin), image path, or Wi-Fi SSID")
    ap.add_argument("--forget", action="store_true", help="wifi: erase stored credentials")
    ap.add_argument("--usb", action="store_true", help="force USB serial")
    ap.add_argument("--host", help="force Wi-Fi host[:port] (default: crowpanel.local, or env EPD_HOST)")
    ap.add_argument("--size", type=int)
    ap.add_argument("--align", default="center", choices=["center", "left"])
    ap.add_argument("--fit", default="contain", choices=["contain", "cover"])
    ap.add_argument("--no-dither", action="store_true")
    ap.add_argument("--partial", action="store_true")
    ap.add_argument("--rotate", type=int, default=0)
    ap.add_argument("--port")
    ap.add_argument("--preview", metavar="PNG")
    a = ap.parse_args()

    img = None
    if a.action == "text":
        text = sys.stdin.read() if a.arg in (None, "-") else a.arg
        img = render_text(text.replace("\\n", "\n"), a.size, a.align)
    elif a.action == "image":
        img = to_1bit(Image.open(a.arg), dither=not a.no_dither, fit=a.fit)

    if img is not None and a.rotate:
        img = img.rotate(a.rotate)
    if a.preview:
        img.save(a.preview)
        print(f"preview saved to {a.preview}")
        return

    if a.action == "wifi":
        import getpass
        if not a.forget and not a.arg:
            sys.exit("usage: epd.py wifi SSID   (or --forget)")
        pw = "" if a.forget else getpass.getpass(f"Password for '{a.arg}': ")
        epd = EPD(a.port, usb=True)
        print("Connecting..." if not a.forget else "Forgetting Wi-Fi...")
        print(epd.set_wifi(None if a.forget else a.arg, pw))
        return

    epd = EPD(a.port, host=a.host, usb=a.usb)
    t = time.time()
    if img is not None:
        r = epd.show(img, partial=a.partial)
    elif a.action == "clear":
        r = epd.clear()
    elif a.action == "sleep":
        r = epd.sleep()
    else:
        r = epd.ping()
    print(f"{r}  via {epd.transport}  ({time.time() - t:.1f}s)")


if __name__ == "__main__":
    main()
