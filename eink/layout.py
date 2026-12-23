"""A small layout kit for 400x300 1-bit dashboards.

    from eink.layout import Screen
    s = Screen()
    header, body = s.box.rows(44, "*")             # 44 px header, rest flexible
    left, right = body.inset(8).cols("2*", "*", gap=8)
    s.fill(header)                                 # black bar
    s.text(header.inset(10, 0), "Friday 19", weight="bold", valign="middle", color=1)
    s.text(left, "12:34", size=None, align="center", valign="middle")   # auto-fit
    s.icon(right.rows("*", 30)[0], "rain")
    s.image()  # -> PIL image, ready for eink.show()

Boxes: Box(x, y, w, h) with .rows(*spec) / .cols(*spec) where each spec is an int (pixels),
"*" or "2*" (flexible share), or a float < 1 (fraction of the box). Colors: 0 = black, 1 = white.
"""
import calendar as _calendar
import datetime as _dt
import math
from typing import List, NamedTuple, Optional, Sequence

from PIL import Image, ImageDraw, ImageFont

from .render import W, H

FONT_FILE = "/System/Library/Fonts/HelveticaNeue.ttc"
FONT_INDEX = {"regular": 0, "bold": 1, "italic": 2, "condensed": 4, "ultralight": 5,
              "light": 7, "black": 9, "medium": 10}
MONO_FILE = "/System/Library/Fonts/Menlo.ttc"
_font_cache = {}


def font(size, weight="regular", mono=False):
    key = (size, weight, mono)
    if key not in _font_cache:
        try:
            if mono:
                f = ImageFont.truetype(MONO_FILE, size, index=1 if weight == "bold" else 0)
            else:
                f = ImageFont.truetype(FONT_FILE, size, index=FONT_INDEX.get(weight, 0))
        except OSError:
            from .render import load_font
            f = load_font(size, bold=weight in ("bold", "black"))
        _font_cache[key] = f
    return _font_cache[key]


class Box(NamedTuple):
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    @property
    def center(self):
        return (self.x + self.w / 2, self.y + self.h / 2)

    @property
    def xyxy(self):
        return (self.x, self.y, self.x + self.w - 1, self.y + self.h - 1)

    def inset(self, dx, dy=None):
        dy = dx if dy is None else dy
        return Box(self.x + dx, self.y + dy, max(0, self.w - 2 * dx), max(0, self.h - 2 * dy))

    def _split(self, total, spec, gap):
        avail = total - gap * (len(spec) - 1)
        fixed, weights = [], []
        for s in spec:
            if isinstance(s, str):
                weights.append(float(s[:-1] or 1) if s.endswith("*") else 1.0)
                fixed.append(None)
            elif isinstance(s, float) and s < 1:
                fixed.append(int(round(total * s)))
                weights.append(0)
            else:
                fixed.append(int(s))
                weights.append(0)
        flex = max(0, avail - sum(f for f in fixed if f is not None))
        wsum = sum(weights) or 1
        sizes = [f if f is not None else int(flex * w / wsum) for f, w in zip(fixed, weights)]
        if weights and any(weights):  # give rounding leftovers to the last flexible cell
            last = max(i for i, w in enumerate(weights) if w)
            sizes[last] += avail - sum(sizes)
        return sizes

    def rows(self, *spec, gap=0) -> List["Box"]:
        out, y = [], self.y
        for h in self._split(self.h, spec, gap):
            out.append(Box(self.x, y, self.w, h))
            y += h + gap
        return out

    def cols(self, *spec, gap=0) -> List["Box"]:
        out, x = [], self.x
        for w in self._split(self.w, spec, gap):
            out.append(Box(x, self.y, w, self.h))
            x += w + gap
        return out

    def grid(self, ncols, nrows, gap=0) -> List[List["Box"]]:
        return [r.cols(*["*"] * ncols, gap=gap) for r in self.rows(*["*"] * nrows, gap=gap)]


class Screen:
    """A 400x300 1-bit drawing surface with box-based helpers."""

    def __init__(self, w=W, h=H):
        self.img = Image.new("1", (w, h), 1)
        self.d = ImageDraw.Draw(self.img)
        self.box = Box(0, 0, w, h)

    def image(self):
        return self.img

    # ---- shapes ----
    def fill(self, box, color=0, radius=0):
        if radius:
            self.d.rounded_rectangle(box.xyxy, radius, fill=color)
        else:
            self.d.rectangle(box.xyxy, fill=color)

    def border(self, box, width=2, color=0, radius=0):
        if radius:
            self.d.rounded_rectangle(box.xyxy, radius, outline=color, width=width)
        else:
            self.d.rectangle(box.xyxy, outline=color, width=width)

    def hline(self, box, y=None, width=2, color=0, dashed=False):
        y = box.y + box.h // 2 if y is None else y
        self._line(box.x, y, box.right - 1, y, width, color, dashed)

    def vline(self, box, x=None, width=2, color=0, dashed=False):
        x = box.x + box.w // 2 if x is None else x
        self._line(x, box.y, x, box.bottom - 1, width, color, dashed)

    def _line(self, x0, y0, x1, y1, width, color, dashed):
        if not dashed:
            self.d.line((x0, y0, x1, y1), fill=color, width=width)
            return
        length = math.hypot(x1 - x0, y1 - y0) or 1
        step = 6
        for t in range(0, int(length), step * 2):
            a, b = t / length, min(1, (t + step) / length)
            self.d.line((x0 + (x1 - x0) * a, y0 + (y1 - y0) * a, x0 + (x1 - x0) * b, y0 + (y1 - y0) * b),
                        fill=color, width=width)

    # ---- text ----
    def fit_size(self, box, text, weight="regular", max_size=200, min_size=8, mono=False, spacing=1.15):
        """Largest font size at which `text` (may contain \\n) fits in box."""
        lo, hi = min_size, max_size
        while lo < hi:
            mid = (lo + hi + 1) // 2
            w, h = self._measure(text, font(mid, weight, mono), spacing)
            if w <= box.w and h <= box.h:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def _measure(self, text, f, spacing):
        lines = text.split("\n")
        w = max(self.d.textlength(l, font=f) for l in lines)
        asc, desc = f.getmetrics()
        return w, int((asc + desc) * spacing) * (len(lines) - 1) + asc + desc

    def text(self, box, text, size=None, weight="regular", align="left", valign="top", color=0,
             mono=False, max_size=200, wrap=False, spacing=1.15, ellipsis=True):
        """Draw text in box. size=None auto-fits (no wrapping unless wrap=True). Returns font size used."""
        text = str(text)
        if wrap:
            size = size or self._fit_wrapped(box, text, weight, max_size, mono, spacing)
            text = "\n".join(self._wrap(text, font(size, weight, mono), box.w))
        elif size is None:
            size = self.fit_size(box, text, weight, max_size, mono=mono, spacing=spacing)
        f = font(size, weight, mono)
        asc, desc = f.getmetrics()
        lh = int((asc + desc) * spacing)
        lines = text.split("\n")
        max_lines = max(1, (box.h - (asc + desc)) // lh + 1) if lh else len(lines)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            if ellipsis:
                lines[-1] = self._truncate(lines[-1] + "…", f, box.w)
        total_h = lh * (len(lines) - 1) + asc + desc
        y = {"top": box.y, "middle": box.y + (box.h - total_h) / 2, "bottom": box.bottom - total_h}[valign]
        for line in lines:
            if ellipsis:
                line = self._truncate(line, f, box.w)
            lw = self.d.textlength(line, font=f)
            x = {"left": box.x, "center": box.x + (box.w - lw) / 2, "right": box.right - lw}[align]
            self.d.text((x, y), line, font=f, fill=color)
            y += lh
        return size

    def _truncate(self, line, f, max_w):
        if self.d.textlength(line, font=f) <= max_w:
            return line
        while line and self.d.textlength(line.rstrip("…") + "…", font=f) > max_w:
            line = line.rstrip("…")[:-1]
        return line.rstrip("…") + "…" if line else ""

    def _wrap(self, text, f, max_w):
        out = []
        for para in text.split("\n"):
            cur = ""
            for word in para.split(" "):
                trial = (cur + " " + word).strip()
                if self.d.textlength(trial, font=f) <= max_w or not cur:
                    cur = trial
                else:
                    out.append(cur)
                    cur = word
            out.append(cur)
        return out

    def _fit_wrapped(self, box, text, weight, max_size, mono, spacing):
        for s in range(max_size, 7, -1):
            f = font(s, weight, mono)
            lines = self._wrap(text, f, box.w)
            if self._measure("\n".join(lines), f, spacing)[1] <= box.h:
                return s
        return 8

    # ---- data widgets ----
    def bar(self, box, fraction, border=2, color=0):
        """Horizontal progress bar."""
        self.border(box, border, color)
        inner = box.inset(border + 1)
        fw = int(inner.w * max(0.0, min(1.0, fraction)))
        if fw > 0:
            self.fill(Box(inner.x, inner.y, fw, inner.h), color)

    def sparkline(self, box, values: Sequence[float], width=2, fill=False, dots=False,
                  lo: Optional[float] = None, hi: Optional[float] = None, color=0):
        """Line chart of values scaled into box. Returns the (x, y) points."""
        vals = [v for v in values if v is not None]
        if len(vals) < 2:
            return []
        lo = min(vals) if lo is None else lo
        hi = max(vals) if hi is None else hi
        span = (hi - lo) or 1
        n = len(values)
        pts = [(box.x + box.w * i / (n - 1), box.bottom - 1 - (box.h - 1) * (v - lo) / span)
               for i, v in enumerate(values) if v is not None]
        if fill:
            self.d.polygon(pts + [(pts[-1][0], box.bottom - 1), (pts[0][0], box.bottom - 1)], fill=color)
        self.d.line(pts, fill=color, width=width, joint="curve")
        if dots:
            for x, y in pts:
                self.d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=color)
        return pts

    def bars(self, box, values: Sequence[float], gap=2, hi: Optional[float] = None, color=0):
        """Vertical bar chart."""
        if not values:
            return
        hi = hi if hi is not None else (max(values) or 1)
        cells = box.cols(*["*"] * len(values), gap=gap)
        for c, v in zip(cells, values):
            h = int(c.h * max(0, min(1, (v or 0) / hi)))
            if h:
                self.fill(Box(c.x, c.bottom - h, c.w, h), color)

    def picture(self, box, img, fit="contain", dither=True):
        """Paste any PIL image into box (dithered to 1-bit)."""
        tmp = img.copy()
        tmp.thumbnail((box.w, box.h)) if fit == "contain" else None
        if fit == "cover":
            from PIL import ImageOps
            tmp = ImageOps.fit(img, (box.w, box.h))
        tmp = tmp.convert("L")
        tmp = tmp.convert("1") if dither else tmp.point(lambda p: 255 if p > 128 else 0, mode="1")
        self.img.paste(tmp, (box.x + (box.w - tmp.width) // 2, box.y + (box.h - tmp.height) // 2))

    def month(self, box, day: Optional[_dt.date] = None, marked=(), first_weekday=0,
              weekday_names=("M", "T", "W", "T", "F", "S", "S"), weight="regular"):
        """Month grid; today is inverted, dates in `marked` are underlined."""
        day = day or _dt.date.today()
        cal = _calendar.Calendar(first_weekday).monthdayscalendar(day.year, day.month)
        names = list(weekday_names[first_weekday:]) + list(weekday_names[:first_weekday])
        rows = box.rows(*["*"] * (len(cal) + 1))
        cell0 = rows[1].cols(*["*"] * 7)[0]
        size = self.fit_size(cell0.inset(max(2, cell0.w // 7), 2), "28", weight, max_size=22)
        for cell, name in zip(rows[0].cols(*["*"] * 7), names):
            self.text(cell, name, size=size, weight="bold", align="center", valign="middle")
        marked = set(marked)
        for week, row in zip(cal, rows[1:]):
            for d, cell in zip(week, row.cols(*["*"] * 7)):
                if not d:
                    continue
                date = _dt.date(day.year, day.month, d)
                color = 0
                if d == day.day:
                    self.fill(cell.inset(1), 0, radius=3)
                    color = 1
                self.text(cell, str(d), size=size, weight=weight, align="center", valign="middle", color=color)
                if date in marked:
                    cx = cell.x + cell.w // 2
                    self.d.line((cx - 5, cell.bottom - 2, cx + 5, cell.bottom - 2), fill=color, width=2)

    # ---- icons ----
    def icon(self, box, name, width=None, color=0):
        """Weather-ish icons drawn with primitives: sun, moon, cloud, partly, rain, drizzle,
        snow, storm, fog. Use eink.data.wmo_icon(code) to map Open-Meteo weather codes."""
        s = min(box.w, box.h)
        b = Box(int(box.x + (box.w - s) / 2), int(box.y + (box.h - s) / 2), s, s)
        lw = width or max(2, s // 16)
        draw = getattr(self, "_icon_" + name, None)
        if draw is None:
            raise ValueError(f"unknown icon {name!r}")
        draw(b, lw, color)

    def _sun(self, cx, cy, r, lw, color, rays=True):
        self.d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=color, width=lw)
        if rays:
            for i in range(8):
                a = i * math.pi / 4
                self.d.line((cx + math.cos(a) * r * 1.45, cy + math.sin(a) * r * 1.45,
                             cx + math.cos(a) * r * 1.95, cy + math.sin(a) * r * 1.95), fill=color, width=lw)

    def _cloud(self, b, lw, color, dy=0.0):
        s = b.w
        x, y = b.x, b.y + s * dy
        # filled black outline, then white interior: a clean cloud silhouette outline
        parts = [(0.10, 0.45, 0.30), (0.30, 0.28, 0.40), (0.58, 0.36, 0.30)]
        base = (x + s * 0.10, y + s * 0.55, x + s * 0.90, y + s * 0.80)
        for grow, fillc in ((lw, color), (0, 1 - color)):
            for px, py, pr in parts:
                self.d.ellipse((x + s * px - grow, y + s * py - grow, x + s * (px + pr) + grow,
                                y + s * (py + pr) + grow), fill=fillc)
            self.d.rounded_rectangle((base[0] - grow, base[1] - grow, base[2] + grow, base[3] + grow),
                                     radius=int(s * 0.12), fill=fillc)

    def _icon_sun(self, b, lw, color):
        cx, cy = b.center
        self._sun(cx, cy, b.w * 0.22, lw, color)

    def _icon_moon(self, b, lw, color):
        cx, cy = b.center
        r = b.w * 0.32
        self.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
        o = r * 0.55
        self.d.ellipse((cx - r + o, cy - r - o * 0.4, cx + r + o, cy + r - o * 0.4), fill=1 - color)

    def _icon_cloud(self, b, lw, color):
        self._cloud(b, lw, color)

    def _icon_partly(self, b, lw, color):
        self._sun(b.x + b.w * 0.36, b.y + b.w * 0.33, b.w * 0.15, lw, color)
        self._cloud(Box(b.x + int(b.w * 0.12), b.y + int(b.w * 0.12), int(b.w * 0.88), int(b.w * 0.88)), lw, color)

    def _precip(self, b, lw, color, kind):
        self._cloud(b, lw, color, dy=-0.12)
        s = b.w
        xs = [0.32, 0.5, 0.68]
        for i, fx in enumerate(xs):
            x = b.x + s * fx
            y0 = b.y + s * (0.74 + (0.04 if i == 1 else 0))
            if kind == "rain":
                self.d.line((x, y0, x - s * 0.06, y0 + s * 0.18), fill=color, width=lw)
            elif kind == "drizzle":
                self.d.line((x, y0 + s * 0.04, x - s * 0.03, y0 + s * 0.1), fill=color, width=lw)
            elif kind == "snow":
                r = max(2, s * 0.035)
                for dy in (0.06, 0.18):
                    self.d.ellipse((x - r, y0 + s * dy - r, x + r, y0 + s * dy + r), fill=color)

    def _icon_rain(self, b, lw, color):
        self._precip(b, lw, color, "rain")

    def _icon_drizzle(self, b, lw, color):
        self._precip(b, lw, color, "drizzle")

    def _icon_snow(self, b, lw, color):
        self._precip(b, lw, color, "snow")

    def _icon_storm(self, b, lw, color):
        self._cloud(b, lw, color, dy=-0.12)
        s, x, y = b.w, b.x, b.y
        self.d.polygon([(x + s * 0.52, y + s * 0.62), (x + s * 0.40, y + s * 0.80), (x + s * 0.50, y + s * 0.80),
                        (x + s * 0.44, y + s * 0.97), (x + s * 0.62, y + s * 0.74), (x + s * 0.52, y + s * 0.74),
                        (x + s * 0.60, y + s * 0.62)], fill=color)

    def _icon_fog(self, b, lw, color):
        s = b.w
        for i, (a, z) in enumerate([(0.15, 0.85), (0.25, 0.95), (0.08, 0.75), (0.2, 0.8)]):
            y = b.y + s * (0.3 + i * 0.13)
            self.d.line((b.x + s * a, y, b.x + s * z, y), fill=color, width=lw)


def preview_icons(path):
    """Debug helper: render every icon to a PNG."""
    s = Screen()
    names = ["sun", "moon", "cloud", "partly", "rain", "drizzle", "snow", "storm", "fog"]
    for name, cell in zip(names, [c for r in s.box.inset(4).grid(5, 2, gap=4) for c in r]):
        top, lab = cell.rows("*", 18)
        s.icon(top, name)
        s.text(lab, name, size=14, align="center")
    s.image().save(path)
