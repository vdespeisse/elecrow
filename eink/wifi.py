"""Find this computer's Wi-Fi network and its password, to hand them to the board.

The password is only ever passed from the OS (keychain / network manager) or from the person
(hidden prompt or dialog) straight to the board. It is never printed or written anywhere.
"""
import getpass
import platform
import re
import subprocess
import sys


def _run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _mac_wifi_device():
    out = _run(["networksetup", "-listallhardwareports"])
    m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\nDevice: (\S+)", out)
    return m.group(1) if m else "en0"


def current_ssid():
    """Name of the Wi-Fi network this computer is on, or None."""
    system = platform.system()
    if system == "Darwin":
        out = _run(["ipconfig", "getsummary", _mac_wifi_device()])
        m = re.search(r"^\s*SSID : (.+)$", out, re.M)
        if m and "redacted" not in m.group(1):
            return m.group(1).strip()
        out = _run(["system_profiler", "SPAirPortDataType"], timeout=30)
        m = re.search(r"Current Network Information:\n\s+(.+):\n", out)
        return m.group(1).strip() if m else None
    if system == "Linux":
        ssid = _run(["iwgetid", "-r"]).strip()
        if ssid:
            return ssid
        for line in _run(["nmcli", "-t", "-f", "active,ssid", "dev", "wifi"]).splitlines():
            if line.startswith("yes:"):
                return line[4:].replace("\\:", ":")
        return None
    if system == "Windows":
        m = re.search(r"^\s*SSID\s*:\s*(.+)$", _run(["netsh", "wlan", "show", "interfaces"]), re.M)
        return m.group(1).strip() if m else None
    return None


def saved_password(ssid):
    """The password this computer saved for `ssid`, or None. The OS may ask the person to allow it."""
    system = platform.system()
    if system == "Darwin":  # macOS shows its own dialog (admin password / allow)
        pw = _run(["security", "find-generic-password", "-D", "AirPort network password",
                   "-a", ssid, "-w"], timeout=120)
        return pw.rstrip("\n") or None
    if system == "Linux":
        pw = _run(["nmcli", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", ssid])
        return pw.rstrip("\n") or None
    if system == "Windows":
        m = re.search(r"Key Content\s*:\s*(.+)$", _run(["netsh", "wlan", "show", "profile",
                                                          f"name={ssid}", "key=clear"]), re.M)
        return m.group(1).strip() if m else None
    return None


def ask_password(ssid):
    """Ask the person: hidden terminal prompt, or a dialog when there is no terminal (AI agents)."""
    if sys.stdin.isatty():
        return getpass.getpass(f"Password for '{ssid}': ")
    system = platform.system()
    if system == "Darwin":
        safe = ssid.replace("\\", "\\\\").replace('"', '\\"')
        out = _run(["osascript", "-e",
                    f'text returned of (display dialog "Wi-Fi password for \\"{safe}\\" '
                    f'(sent only to the e-ink board):" default answer "" with hidden answer '
                    f'with title "CrowPanel Wi-Fi")'], timeout=300)
        return out.rstrip("\n") or None
    if system == "Linux":
        out = _run(["zenity", "--password", f"--title=Wi-Fi password for {ssid}"], timeout=300)
        return out.rstrip("\n") or None
    return None
