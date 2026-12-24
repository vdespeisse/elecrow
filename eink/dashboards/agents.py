"""Claude Code agents dashboard: which sessions need input, are done, or are still working.

Run:  eink dash agents              (live; add --every 5 to react faster)
      eink dash agents --preview out.png

The states come from `claude agents --json --all`, the documented way to read them from a script
(https://code.claude.com/docs/en/agent-view). It does not say since when a session is in its state,
so that is read, best effort, from the timestamps Claude Code keeps in its config folder.
Prompts and conversations are never read.

collect() gathers the records, render() draws them: render(records=[...]) takes records like
    {"name": "fix login", "folder": "webapp", "state": NEEDS, "since": <unix seconds or None>,
     "detail": "permission prompt"}
"""
import datetime as dt
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import time
import unicodedata

from eink.layout import Box, Screen, font

NEEDS, FAILED, UNKNOWN, DONE, STOPPED, WORKING = (
    "needs input", "failed", "unknown", "done", "stopped", "working")
ORDER = (NEEDS, FAILED, UNKNOWN, DONE, STOPPED, WORKING)  # most important first

TIMEOUT = 4             # seconds; a normal call takes about 0.1 s
FINISHED_FOR = 86400    # finished background sessions stay listed this long


class CollectError(Exception):
    """str(e) is the headline for the panel, e.hint says what to do about it."""

    def __init__(self, title, hint=""):
        super().__init__(title)
        self.hint = hint


# ---------------------------------------------------------------- collecting

def find_claude():
    """Path of the claude executable, also when PATH is minimal (cron, launchd...), or None."""
    found = shutil.which("claude")
    if found:
        return found
    home = os.path.expanduser("~")
    patterns = [os.path.join(home, *p.split("/")) for p in (
        ".local/bin/claude", ".claude/local/claude", ".npm-global/bin/claude", ".bun/bin/claude",
        ".volta/bin/claude", ".nvm/versions/node/*/bin/claude",
        ".local/bin/claude.exe", "AppData/Roaming/npm/claude.cmd")]
    patterns += ["/opt/homebrew/bin/claude", "/usr/local/bin/claude", "/usr/bin/claude",
                 "/home/linuxbrew/.linuxbrew/bin/claude"]
    for pattern in patterns:
        for path in sorted(glob.glob(pattern), reverse=True):
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def _run(cmd, timeout):
    """(exit code, stdout, stderr). On timeout, also kills what the command itself started."""
    env = dict(os.environ)
    # an npm-installed claude needs the `node` that sits next to it
    env["PATH"] = os.path.dirname(cmd[0]) + os.pathsep + env.get("PATH", os.defpath)
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=os.path.expanduser("~"), env=env, start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if hasattr(os, "killpg"):
            os.killpg(p.pid, signal.SIGKILL)
        else:
            p.kill()
        p.wait()
        raise
    return p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def fetch(timeout=TIMEOUT):
    """The session list as Claude Code prints it. Raises CollectError."""
    exe = find_claude()
    if not exe:
        raise CollectError("Claude Code not found", "Install it, or put the claude command on the PATH.")
    try:
        code, out, err = _run([exe, "agents", "--json", "--all"], timeout)
        if code and "unknown option" in err and "--all" in err:
            code, out, err = _run([exe, "agents", "--json"], timeout)
    except subprocess.TimeoutExpired:
        raise CollectError("Claude Code did not answer", f"No reply within {timeout} s. Will try again.")
    except OSError as e:
        raise CollectError("Could not run Claude Code", e.strerror or type(e).__name__)
    if code:
        if "unknown option" in err or "unknown command" in err:
            raise CollectError("Claude Code is too old", "It cannot list its agents yet. Run: claude update")
        lines = err.strip().splitlines()
        raise CollectError("Claude Code reported an error", lines[0][:160] if lines else f"Exit code {code}")
    try:
        rows = json.loads(out)
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise CollectError("Unexpected answer from Claude Code", "Its agent list could not be read.")
    return rows


def classify(row):
    """(state, detail) for one session as printed by `claude agents --json`.

    Background sessions have `state`; sessions with a live process have `status`. An interactive
    session that is `idle` finished its turn and waits for the next prompt: that is "done".
    """
    state, status = row.get("state"), row.get("status")
    if status == "waiting" or state == "blocked":
        return NEEDS, str(row.get("waitingFor") or "")
    if state is not None:
        known = {"working": WORKING, "done": DONE, "failed": FAILED, "stopped": STOPPED}
        value = state
    else:
        known = {"busy": WORKING, "idle": DONE}
        value = status
    if isinstance(value, str) and value in known:
        return known[value], ""
    return UNKNOWN, f"state: {value}" if value else "no state given"


def _since(row, config_dir):
    """When the session entered its state (unix seconds) or None. These files are not a stable interface."""
    try:
        if row.get("pid"):
            with open(os.path.join(config_dir, "sessions", f"{int(row['pid'])}.json"), encoding="utf-8") as f:
                rec = json.load(f)
            if rec.get("sessionId") == row.get("sessionId"):
                return float(rec["statusUpdatedAt"]) / 1000
        elif re.fullmatch(r"[\w-]+", str(row.get("id") or "")):
            # no process: the job file was last written when the state changed. Its content
            # includes the prompt, so only look at the date.
            return os.path.getmtime(os.path.join(config_dir, "jobs", row["id"], "state.json"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def collect(now=None, timeout=TIMEOUT):
    """Records for render(). Raises CollectError."""
    now = time.time() if now is None else now
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    records = []
    for row in fetch(timeout):
        state, detail = classify(row)
        since = _since(row, config_dir)
        if state in (DONE, STOPPED, FAILED) and not row.get("pid"):
            started = row.get("startedAt")
            last = since or (started / 1000 if isinstance(started, (int, float)) else now)
            if now - last > FINISHED_FOR:
                continue
        folder = os.path.basename(str(row.get("cwd") or "").rstrip("/\\"))
        records.append({"name": row.get("name"), "folder": folder, "state": state,
                        "since": since, "detail": detail})
    return records


# ---------------------------------------------------------------- drawing

def _clean(text):
    """One line, without emoji or characters the panel font cannot draw."""
    f = font(16)
    missing = bytes(f.getmask("\uffff"))
    out = []
    for ch in unicodedata.normalize("NFC", str(text or "")):
        if ch.isspace():
            out.append(" ")
        elif unicodedata.category(ch)[0] != "C" and unicodedata.category(ch) not in ("So", "Sk", "Mn", "Me") \
                and bytes(f.getmask(ch)) != missing:
            out.append(ch)
    return " ".join("".join(out).split())


def _ago(since, now):
    if since is None:
        return ""
    m = max(0, int(now - since)) // 60
    if m < 1:
        return "<1m"
    if m < 60:
        return f"{m}m"
    return f"{m // 60}h" if m < 48 * 60 else f"{m // 1440}d"


def _mark(s, box, state, color):
    """A shape per state, so that states differ without reading."""
    cx, cy = int(box.x + box.w / 2), int(box.y + box.h / 2)
    r = min(box.w, box.h) // 2
    circle = (cx - r, cy - r, cx + r, cy + r)
    if state == NEEDS:
        s.d.ellipse(circle, fill=color)
        s.d.rectangle((cx - 1, cy - r + 4, cx + 1, cy + 1), fill=1 - color)
        s.d.rectangle((cx - 1, cy + r - 5, cx + 1, cy + r - 3), fill=1 - color)
    elif state == DONE:
        s.d.line((cx - r + 1, cy, cx - 2, cy + r - 3, cx + r - 1, cy - r + 3), fill=color, width=3)
    elif state == WORKING:
        for dx in (-5, 0, 5):
            s.d.rectangle((cx + dx - 1, cy - 1, cx + dx + 1, cy + 1), fill=color)
    elif state == FAILED:
        q = r - 2
        s.d.line((cx - q, cy - q, cx + q, cy + q), fill=color, width=3)
        s.d.line((cx - q, cy + q, cx + q, cy - q), fill=color, width=3)
    elif state == STOPPED:
        s.d.rectangle((cx - r + 3, cy - r + 3, cx + r - 3, cy + r - 3), fill=color)
    else:
        s.d.ellipse(circle, outline=color, width=2)
        s.text(Box(cx - r, cy - r, 2 * r + 1, 2 * r + 1), "?", size=12, weight="bold", align="center",
               valign="middle", color=color)


def _row(s, box, rec, now, tall):
    """One agent: two lines when tall, else one. Agents needing input are white on black."""
    state = rec["state"]
    alert = state == NEEDS
    ink = 1 if alert else 0
    if alert:
        s.fill(Box(box.x, box.y, box.w, box.h - 3), 0, radius=5)
    inner = Box(box.x + 8, box.y, box.w - 16, box.h - 3)
    mark, rest = inner.cols(17, "*", gap=8)
    _mark(s, mark, state, ink)
    ago = _ago(rec.get("since"), now)
    folder = _clean(rec.get("folder"))
    name = _clean(rec.get("name")) or folder or "unnamed session"
    if tall:
        text, right = rest.cols("*", 52, gap=6)
        top, bottom = text.inset(0, 1).rows("*", 17)
        s.text(top, name, size=18, weight="bold", valign="middle", color=ink)
        parts = [_clean(rec.get("detail")) or state] if alert or state == UNKNOWN else [state]
        if folder and folder != name:
            parts.append(folder)
        s.text(bottom, "  ·  ".join(parts), size=14, valign="middle", color=ink)
        s.text(right, ago, size=20, weight="bold", align="right", valign="middle", color=ink)
    else:
        label_w = int(s.d.textlength(state, font=font(14))) + 2
        text, label, right = rest.cols("*", label_w, 34, gap=6)
        s.text(text, name, size=15, weight="bold" if alert else "medium", valign="middle", color=ink)
        s.text(label, state, size=14, align="right", valign="middle", color=ink)
        s.text(right, ago, size=14, weight="bold", align="right", valign="middle", color=ink)


TALL, SHORT, MORE = 43, 25, 20


def _plan(recs, height):
    """[(record, tall)] that fit in height, keeping room for the "+N more" line if some do not."""
    urgent = sum(r["state"] == NEEDS for r in recs)
    if len(recs) * TALL <= height:
        return [(r, True) for r in recs]
    # big rows for the urgent ones as long as all of them fit; otherwise fit in as many as possible
    big = urgent * TALL + (MORE if urgent < len(recs) else 0) <= height
    room = height if urgent * (TALL if big else SHORT) + (len(recs) - urgent) * SHORT <= height \
        else height - MORE
    out = []
    for r in recs:
        tall = big and r["state"] == NEEDS
        room -= TALL if tall else SHORT
        if room < 0:
            break
        out.append((r, tall))
    return out


def _tally(recs):
    counts = [(st, sum(r["state"] == st for r in recs)) for st in ORDER]
    return [(st, n) for st, n in counts if n]


def _message(s, box, title, hint):
    top, bottom = box.inset(24, 20).rows("*", "*", gap=8)
    s.text(top, title, size=28, weight="bold", align="center", valign="bottom", wrap=True)
    s.text(bottom, _clean(hint), size=17, align="center", wrap=True)


def render(records=None, now=None):
    """The dashboard as a PIL image. Without records, asks Claude Code. now: unix seconds."""
    now = time.time() if now is None else now
    error = None
    if records is None:
        try:
            records = collect(now)
        except CollectError as e:
            records, error = [], e
    recs = sorted(records, key=lambda r: (ORDER.index(r["state"]), -(r.get("since") or 0)))
    urgent = sum(r["state"] == NEEDS for r in recs)

    s = Screen()
    header, body = s.box.rows(54, "*")
    ink = 0
    if urgent:
        s.fill(header)
        ink = 1
    else:
        s.hline(header, y=header.bottom - 2, width=2)
    left, right = header.inset(10, 5).cols("*", 146, gap=8)
    if error:
        title = "Claude agents"
    elif urgent:
        title = f"{urgent} need{'s' if urgent == 1 else ''} input"
    elif any(r["state"] in (FAILED, UNKNOWN) for r in recs):
        title = "Check agents"
    else:
        title = "All clear" if recs else "Claude agents"
    s.text(left, title, weight="bold", valign="middle", max_size=34, color=ink)
    clock, tally = right.rows("*", "*")
    rest = {st: n for st, n in _tally(recs) if st != NEEDS}
    odd = rest.pop(FAILED, 0) + rest.pop(UNKNOWN, 0)
    done = rest.pop(DONE, 0) + rest.pop(STOPPED, 0)
    at = "at " + dt.datetime.fromtimestamp(now).strftime("%H:%M")
    s.text(clock, f"{odd} to check, {at}" if odd else at, size=14, align="right", valign="middle", color=ink)
    words = [f"{done} done"] if done else []
    words += [f"{rest[WORKING]} working"] if WORKING in rest else []
    s.text(tally, ", ".join(words), size=15, weight="bold", align="right", valign="middle", color=ink)

    if error:
        _message(s, body, str(error), error.hint)
        return s.image()
    if not recs:
        _message(s, body, "No agents running", "Start one with: claude")
        return s.image()

    area = Box(body.x + 6, body.y + 5, body.w - 12, body.h - 6)
    shown = _plan(recs, area.h)
    y = area.y
    for rec, tall in shown:
        h = TALL if tall else SHORT
        _row(s, Box(area.x, y, area.w, h), rec, now, tall)
        y += h
    hidden = recs[len(shown):]
    if hidden:
        what = ", ".join(f"{n} {'need input' if st == NEEDS and n > 1 else st}" for st, n in _tally(hidden))
        s.text(Box(area.x + 33, area.bottom - MORE, area.w - 41, MORE), f"+{len(hidden)} more: {what}",
               size=14, weight="bold", valign="middle")
    return s.image()
