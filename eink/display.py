"""Connection to the CrowPanel display, over Wi-Fi (TCP) or USB serial."""
import glob
import os
import socket
import threading
import time

from .codec import encode_z
from .render import W, H, FRAME, pack, to_1bit

BAUD = 115200
DEFAULT_HOST = "crowpanel.local"
TCP_PORT = 3333


CH340_VID = 0x1A86  # the board's USB-serial chip


def find_port():
    """The board's USB serial port on macOS, Linux or Windows."""
    ports = []
    try:
        from serial.tools import list_ports
        ports = sorted(p.device for p in list_ports.comports() if p.vid == CH340_VID)
    except Exception:
        pass
    if not ports:
        ports = sorted(glob.glob("/dev/cu.usbserial-*") + glob.glob("/dev/cu.wchusbserial*")
                       + glob.glob("/dev/ttyUSB*"))
    if not ports:
        raise RuntimeError("No CrowPanel found: not reachable on Wi-Fi and no USB serial port.")
    return ports[0]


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
        raise RuntimeError(f"Could not reach the display at {host}")
    return _Serial(port)


class Display:
    """Connection to the display. Display() picks Wi-Fi if reachable, else USB."""

    def __init__(self, port=None, host=None, usb=False):
        self._args = (host, usb, port)
        self.t = connect(host, usb, port)
        self.info = ""
        self.last = None          # bytes of the frame on the panel, if known (enables deltas)
        self.compress = True
        self.bytes_sent = 0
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
        self.bytes_sent += n + 7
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
        return self.send_frame(to_1bit(img), partial)

    def send_frame(self, img, partial=False):
        """Send an already-converted 400x300 mode '1' image (compressed / as a delta when smaller)."""
        raw = pack(img)
        if self.compress:
            z = encode_z(raw, partial, self.last)
            if len(z) < len(raw):
                try:
                    r = self.cmd(b"Z", z)
                    self.last = raw
                    return r
                except RuntimeError as e:
                    if "unknown-mode" not in str(e) and "crc" not in str(e) and "bad-" not in str(e):
                        raise
                    self.compress = "unknown-mode" not in str(e)  # old firmware: stop trying
                    self.last = None
        r = self.cmd(b"P" if partial else b"F", raw)
        self.last = raw
        return r

    def clear(self):
        r = self.cmd(b"C")
        self.last = bytes(FRAME)
        return r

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

    def reconnect(self):
        try:
            self.t.close()
        except OSError:
            pass
        self.t = connect(*self._args)
        self.last = None
        self._sync()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# Backwards-compatible name
EPD = Display

