"""Fleet dashboard: is anything wrong, and where? Status and CPU of a handful of machines.

Run:  eink dash fleet               (live, refreshes every minute; --every 5 also works)
      eink dash fleet --preview out.png

THE DATA IS SIMULATED. No machine is contacted: names, load and incidents are all invented.
To show a real fleet, replace fetch_fleet(); everything below "drawing" only uses its records.
It returns a list of dicts, one per machine, in display order:

    name          "web-01"
    role          "website"; a word, shown next to the name
    status        "ok", "warn" or "down"
    cpu           percent 0-100, or None when unknown / down
    cpu_history   the last HISTORY one-minute samples, oldest first, the last one being `cpu`;
                  None for the minutes without data
    mem           percent 0-100, or None
    uptime_s      seconds since boot, or None when down
    issue         what is wrong, very short ("disk 94%"); replaces the role. "" when ok
    message       what is wrong, one sentence for the bottom of the screen. "" when ok
    status_for_s  seconds it has been in warn / down, or None

If the real source is unreachable, raise OSError or RuntimeError: the live loop retries.
"""
import datetime as dt
import math
import random

from eink.layout import Box, Screen, font

HISTORY = 30  # CPU samples per machine, one per minute


# ---------------------------------------------------------------- simulated data
# Everything is a pure function of the time, because this module is re-imported on every render:
# the same moment always gives the same fleet, so histories agree from one render to the next.

# name, role, usual CPU %, extra CPU % in office hours, memory %, boot date (None: last crash in INCIDENTS)
MACHINES = [
    ("web-01", "website", 16, 26, 46, dt.datetime(2026, 9, 3, 2, 14)),
    ("web-02", "website", 14, 25, 44, None),
    ("db-01", "database", 24, 22, 71, None),
    ("mail-01", "e-mail", 9, 12, 38, dt.datetime(2025, 11, 18, 23, 5)),
    ("dns-01", "DNS", 3, 3, 17, None),
    ("ci-01", "builds", 12, 38, 52, None),
    ("backup-01", "backups", 6, 0, 29, None),
    ("legacy-01", "unknown", 2, 0, 88, dt.datetime(2014, 6, 11, 9, 30)),
]

# machine, issue, warning minutes, down minutes (0: never goes down), CPU % and memory % it drifts to
# (None: unaffected), message while in warning, message while down
INCIDENTS = [
    ("web-01", "cert", 8, 0, None, None, "Certificate expired. Reminders went to Kevin (left 2019).", ""),
    ("web-02", "memory", 6, 6, 82, 98, "Memory leak. Known since March.", "Out of memory. Ticket closed as 'works for me'."),
    ("web-02", "CPU", 9, 0, 97, None, "Traffic spike. It is one bot, and it is ours.", ""),
    ("db-01", "CPU", 9, 0, 99, 90, "Runaway query. SELECT * strikes again.", ""),
    ("db-01", "disk {disk}%", 6, 7, 55, None, "Disk almost full of debug logs.", "Disk full. The logs explain why, at length."),
    ("mail-01", "queue", 9, 0, 91, 74, "Mail queue: 41,000. Somebody hit reply all.", ""),
    ("dns-01", "", 0, 9, None, None, "", "Not responding. It is always DNS."),
    ("ci-01", "CPU", 10, 0, 100, 85, "CPU pegged for one npm install.", ""),
    ("ci-01", "memory", 4, 7, 95, 99, "Build is eating all the memory.", "Killed by its own test suite."),
    ("backup-01", "disk {disk}%", 10, 0, 40, None, "Disk filling up. It is backing up the backups.", ""),
    ("backup-01", "", 0, 10, None, None, "", "Unplugged to charge a phone."),
    ("legacy-01", "84\u00b0C", 9, 0, 34, None, "Running hot. Do not touch. Do not reboot.", ""),
]
BOOTING = "Back up. Cause unknown, so it is fixed."

SLOT = 1800      # incidents are planned per half hour, and each one fits inside its slot
RAMP = 120       # seconds of drift before the warning, and back to normal afterwards
BOOT = 120       # seconds of "rebooting" after an outage
LOOKBACK = 200   # slots searched for the last crash of a machine (about four days)


def _plan(slot):
    """Incidents of one half hour: [(incident, start of warning, start of outage, end of outage, end)]."""
    rng = random.Random(f"fleet-slot-{slot}")
    out = []
    for inc in rng.sample(INCIDENTS, rng.choice([0, 1, 1, 2])):
        if any(inc[0] == other[0][0] for other in out):
            continue
        warn, down = inc[2] * 60, inc[3] * 60
        length = RAMP + warn + down + (BOOT if down else 0) + RAMP
        t0 = slot * SLOT + rng.randrange(0, SLOT - length + 1, 60) + RAMP
        t1, t2 = t0 + warn, t0 + warn + down
        out.append((inc, t0, t1, t2, t2 + (BOOT if down else 0)))
    return out


def _noise(key, t, period):
    """Smooth repeatable noise in 0..1 with a new random level every `period` seconds."""
    i, f = divmod(t / period, 1)
    a, b = (random.Random(f"{key}/{period}/{int(i) + k}").random() for k in (0, 1))
    return a + (b - a) * f * f * (3 - 2 * f)


def _reading(machine, t, plans):
    """(status, cpu, mem, issue, message, seconds in that status) of one machine at timestamp t."""
    name, _, base, office, mem, _ = machine
    hour = dt.datetime.fromtimestamp(t)
    hour = hour.hour + hour.minute / 60 + hour.second / 3600
    busy = math.exp(-((hour - 14) / 4.5) ** 2)
    level = base + office * busy
    cpu = level * (0.55 + 0.6 * _noise(name, t, 420) + 0.3 * _noise(name, t, 90)) + 3 * _noise(name, t, 5)
    mem = mem + 6 * _noise(name + "mem", t, 1500) - 3

    status, issue, message, since = "ok", "", "", None
    for inc, warn_at, down_at, up_at, end in plans:
        if inc[0] != name or not warn_at - RAMP <= t < end + RAMP:
            continue
        _, label, _, down, cpu_to, mem_to, warn_msg, down_msg = inc
        if down and down_at <= t < up_at:
            return "down", None, None, "no ping", down_msg, t - down_at
        if down and t >= up_at:       # rebooting: busy, then settling; memory starts out empty
            settle = min(1, (t - up_at) / (BOOT + RAMP))
            cpu += (88 - cpu) * (1 - settle)
            mem *= 0.5 + 0.5 * settle
            if t < end:
                status, issue, message, since = "warn", "rebooted", BOOTING, t - up_at
        else:
            pull = min(1, (t - warn_at + RAMP) / RAMP, (end + RAMP - t) / RAMP)
            if cpu_to is not None:
                cpu += (cpu_to - 2 + 4 * _noise(name, t, 40) - cpu) * pull
            if mem_to is not None:
                mem += (mem_to - mem) * pull
            begin, stop = warn_at - RAMP // 2, down_at if down else end + RAMP // 2  # halfway in the drift
            if warn_msg and begin <= t < stop:
                disk = 91 + int(8 * (t - begin) / (stop - begin))
                status, issue, message, since = "warn", label.format(disk=disk), warn_msg, t - begin
    return status, max(1, min(100, round(cpu))), max(1, min(100, round(mem))), issue, message, since


def fetch_fleet(now):
    """The state of every machine at `now` (a datetime). SIMULATED: replace with your own source."""
    t = int(now.timestamp())
    # Whole minutes strictly before now, then now itself: bars never change once drawn.
    first = (t - 1) // 60 * 60
    samples = [first - 60 * k for k in range(HISTORY - 2, -1, -1)] + [t]
    slot = t // SLOT
    recent = [p for k in range(slot - LOOKBACK, slot + 1) for p in _plan(k)]
    near = [p for p in recent if p[4] + RAMP > samples[0]]

    fleet = []
    for m in MACHINES:
        history = [_reading(m, s, near)[1] for s in samples]
        status, cpu, mem, issue, message, since = _reading(m, t, near)
        if m[5]:
            boot = m[5].timestamp()
        else:
            boot = max((p[3] for p in recent if p[0][0] == m[0] and p[0][3] and p[3] <= t),
                       default=(slot - LOOKBACK) * SLOT)
        fleet.append(dict(name=m[0], role=m[1], status=status, cpu=cpu, cpu_history=history, mem=mem,
                          uptime_s=None if status == "down" else t - boot,
                          issue=issue, message=message, status_for_s=since))
    return fleet


# ---------------------------------------------------------------- drawing
# The blacker the screen, the worse the day: healthy rows are plain, warnings are outlined,
# and a machine that is down is a solid black row (as is the header).

MAX_ROWS = 9
QUIPS = ["Suspiciously quiet.", "Nobody will thank you for this.", "Do not deploy anything.",
         "Quick, look busy.", "Must be a holiday."]


def render(now=None):
    now = now or dt.datetime.now()
    fleet = fetch_fleet(now)
    down = [m for m in fleet if m["status"] == "down"]
    warn = [m for m in fleet if m["status"] == "warn"]

    s = Screen()
    header, titles, body, footer = s.box.rows(40, 17, "*", 47)
    _header(s, header, now, fleet, down, warn)

    shown = fleet
    if len(fleet) > MAX_ROWS:  # too many to list: problems first in line for a row, order kept
        rank = {"down": 0, "warn": 1}
        shown = sorted(range(len(fleet)), key=lambda i: (rank.get(fleet[i]["status"], 2), i))[:MAX_ROWS]
        shown = [fleet[i] for i in sorted(shown)]
    _titles(s, titles, len(fleet) - len(shown))
    row_h = min(28, body.h // max(1, len(shown)))
    for i, m in enumerate(shown):
        _row(s, Box(body.x + 2, body.y + i * row_h, body.w - 4, row_h), m)

    _footer(s, footer, now, fleet, down + warn)
    return s.image()


def _header(s, box, now, fleet, down, warn):
    ink = 1 if down else 0
    if down:
        s.fill(box)
    else:
        s.hline(box, y=box.bottom - 2, width=2)
    left, right = box.inset(8, 0).cols("*", 112, gap=8)
    icon, left = left.cols(26, "*", gap=8)
    parts = [f"{len(down)} DOWN"] if down else []
    if warn:
        parts.append(f"{len(warn)} WARNING" + ("S" if len(warn) > 1 else ""))
    _status_icon(s, icon, "down" if down else "ok" if fleet and not warn else "warn", 24, ink)
    text = ", ".join(parts) or (f"ALL {len(fleet)} UP" if fleet else "NO MACHINES")
    s.text(left, text, weight="bold", valign="middle", color=ink, max_size=26)
    clock, load = right.rows(22, "*")
    s.text(clock, now.strftime("%H:%M"), size=19, weight="bold", align="right", valign="middle", color=ink)
    s.text(load, f"fleet CPU {_pct(_mean(fleet, 'cpu'))}", size=13, align="right", color=ink)


def _columns(row):
    """icon, name, role, CPU bar, CPU %, history, memory"""
    return row.inset(4, 0).cols(18, 84, 62, "*", 44, HISTORY * 2, 36, gap=5)


def _titles(s, box, hidden):
    c = _columns(box.inset(2, 0))
    s.text(Box(c[1].x, box.y, c[2].right - c[1].x, box.h), f"+{hidden} not shown" if hidden else "machine",
           size=12, valign="middle")
    s.text(c[3], "CPU", size=12, valign="middle")
    s.text(Box(c[5].x, box.y, c[5].w + 8, box.h), f"last {HISTORY} min", size=12, valign="middle")
    s.text(c[6], "mem", size=12, align="right", valign="middle")


def _row(s, row, m):
    status = m["status"]
    ink = 0
    if status == "down":
        s.fill(row.inset(0, 1))
        ink = 1
    elif status == "warn":
        s.border(row.inset(0, 1), 2)
    icon, name, role, bar, pct, hist, mem = _columns(row)
    _status_icon(s, icon, status, 16, ink)
    s.text(name, _shorten(s, m["name"], name.w), size=15, weight="bold", valign="middle", color=ink)
    s.text(role, m["issue"] or m["role"], size=13, weight="regular" if status == "ok" else "bold",
           valign="middle", color=ink)
    if status == "down":  # words instead of an empty bar, which would look like an idle machine
        s.text(Box(bar.x, row.y, pct.right - bar.x, row.h), "DOWN " + _ago(m["status_for_s"]),
               weight="bold", valign="middle", color=ink, max_size=15)
    else:
        s.bar(Box(bar.x, row.y + (row.h - 12) // 2, bar.w, 12), (m["cpu"] or 0) / 100, border=1)
        s.text(pct, _pct(m["cpu"]), size=15, weight="bold", align="right", valign="middle")
        s.text(mem, _pct(m["mem"]), size=13, align="right", valign="middle")
    _history(s, Box(hist.x, row.y + 4, hist.w, row.h - 8), m["cpu_history"], ink)


def _history(s, box, values, ink):
    """One 2 px bar per minute, 0-100%. No data leaves a gap; even 0% leaves a mark."""
    for i, v in enumerate(values[-HISTORY:]):
        if v is not None:
            h = max(1, round(box.h * min(100, v) / 100))
            s.fill(Box(box.x + 2 * i, box.bottom - h, 2, h), ink)


def _footer(s, box, now, fleet, problems):
    s.hline(box, y=box.y + 1, width=2)
    one, two = Box(box.x + 8, box.y + 5, box.w - 16, box.h - 7).rows("*", "*")
    if len(problems) == 1:
        m = problems[0]
        state = "down" if m["status"] == "down" else "warning"
        s.text(one, f"{m['name']}: {state} for {_ago(m['status_for_s'])}", size=15, weight="bold", valign="middle")
        s.text(two, m["message"], size=14, valign="middle")
    elif problems:
        for line, m in zip((one, two), problems):
            w = int(s.d.textlength(m["name"], font=font(14, "bold"))) + 8
            name, text = line.cols(w, "*")
            s.text(name, m["name"], size=14, weight="bold", valign="middle")
            s.text(text, m["message"], size=13, valign="middle")
    elif fleet:
        s.text(one, "Nothing is on fire. " + QUIPS[int(now.timestamp()) // 3600 % len(QUIPS)],
               size=15, weight="bold", valign="middle")
        oldest = max(fleet, key=lambda m: m["uptime_s"] or 0)
        s.text(two, f"Longest without a reboot: {oldest['name']}, {_ago(oldest['uptime_s'])}", size=14, valign="middle")


def _status_icon(s, box, status, size, ink):
    x, y = box.x + (box.w - size) // 2, box.y + (box.h - size) // 2
    e, w = size - 1, max(2, size // 6)
    if status == "down":
        a, b = size // 6, e - size // 6
        s.d.line((x + a, y + a, x + b, y + b), fill=ink, width=w + 1)
        s.d.line((x + a, y + b, x + b, y + a), fill=ink, width=w + 1)
    elif status == "warn":
        s.d.polygon([(x + e / 2, y), (x + e, y + e), (x, y + e)], fill=ink)
        cx = x + size // 2 - 1
        s.d.rectangle((cx, y + size * 0.38, cx + 1, y + size * 0.66), fill=1 - ink)
        s.d.rectangle((cx, y + size * 0.78, cx + 1, y + size * 0.78 + 1), fill=1 - ink)
    else:
        s.d.line([(x + size * 0.15, y + size * 0.55), (x + size * 0.4, y + size * 0.8),
                  (x + size * 0.85, y + size * 0.22)], fill=ink, width=w)


def _shorten(s, name, width):
    """Cut a long name in the middle: the end is what tells node-17 from node-18."""
    f, cut = font(15, "bold"), name
    keep = len(name) - 1
    while s.d.textlength(cut, font=f) > width and keep > 1:
        cut = name[:keep // 2] + "\u2026" + name[len(name) - (keep - keep // 2):]
        keep -= 1
    return cut


def _mean(fleet, key):
    values = [m[key] for m in fleet if m[key] is not None]
    return sum(values) / len(values) if values else None


def _pct(value):
    return "--" if value is None else f"{value:.0f}%"


def _ago(seconds):
    seconds = int(seconds or 0)
    if seconds < 60:
        return "<1 min"
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 2 * 86400:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400:,} days"
