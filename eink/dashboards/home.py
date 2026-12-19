"""Home dashboard: date header, big clock, current weather, agenda (or month), 24 h temperature.

Run:  eink dash            (live, refreshes every minute)
      eink dash --preview out.png
Copy this file to make your own; any file with a render() returning a PIL image works with
`eink show my_dash.py --every 60`.
"""
import datetime as dt

from eink import data
from eink.layout import Box, Screen


def render(now=None, cfg=None):
    cfg = data.load_config() if cfg is None else cfg
    lang = cfg.get("lang", "en")
    now = now or dt.datetime.now()
    s = Screen()

    header, body, footer = s.box.rows(34, "*", 72)

    # --- header: date and place, white on black
    s.fill(header)
    hl, hr = header.inset(10, 0).cols("*", 150)
    s.text(hl, data.long_date(now, lang), size=20, weight="bold", valign="middle", color=1)

    wx, loc, err = None, None, None
    try:
        loc = data.location(cfg)
        if loc:
            wx = data.weather(loc["lat"], loc["lon"], cfg.get("units", "celsius"))
    except Exception as e:  # offline or bad config: keep the clock working
        err = str(e)
    if loc:
        s.text(hr, loc["name"], size=16, align="right", valign="middle", color=1)

    # --- body: clock + weather on the left, agenda or month on the right
    left, right = body.inset(8, 6).cols("*", 150, gap=12)
    s.vline(Box(left.right + 5, left.y + 4, 1, left.h - 8), width=1, dashed=True)

    clock, wxrow = left.rows("*", 64 if (wx or err or not loc) else 0, gap=2)
    s.text(clock, now.strftime("%H:%M"), weight="bold", align="center", valign="middle", max_size=110)

    if wx:
        icon_box, txt = wxrow.cols(62, "*", gap=6)
        s.icon(icon_box, data.wmo_icon(wx["code"], wx["is_day"]))
        t1, t2 = txt.rows("*", 20)
        temp_w = s.d.textlength(f"{wx['temp']:.0f}°", font=_f(36, "bold"))
        tb, lb = t1.cols(int(temp_w) + 6, "*")
        s.text(tb, f"{wx['temp']:.0f}°", size=36, weight="bold", valign="middle")
        s.text(lb, data.wmo_label(wx["code"], lang), size=16, valign="middle")
        s.text(t2, f"{wx['min']:.0f}° / {wx['max']:.0f}°   " + ("pluie" if lang == "fr" else "rain") +
               f" {wx['rain_chance'] or 0:.0f}%", size=14, valign="middle")
    elif wxrow.h:
        msg = err or "eink config --city <your city>"
        s.text(wxrow, msg, size=13, valign="middle", wrap=True)

    _agenda_or_month(s, right, now, cfg, lang)

    # --- footer: next 24 h temperature curve + rain chance bars
    s.hline(footer, y=footer.y, width=2)
    if wx and len(wx["hourly_temp"]) > 2:
        chart, labels = footer.inset(10, 6).rows("*", 14)
        lo, hi = min(wx["hourly_temp"]), max(wx["hourly_temp"])
        lab_w = 34
        ylab, plot = chart.cols(lab_w, "*")
        s.text(Box(ylab.x, ylab.y - 2, ylab.w, 14), f"{hi:.0f}°", size=12)
        s.text(Box(ylab.x, ylab.bottom - 12, ylab.w, 14), f"{lo:.0f}°", size=12)
        rain_h = Box(plot.x, plot.bottom - 14, plot.w, 14)
        s.bars(rain_h, [r or 0 for r in wx["hourly_rain"]], gap=2, hi=100)
        s.sparkline(Box(plot.x, plot.y + 2, plot.w, plot.h - 18), wx["hourly_temp"], width=3, lo=lo, hi=hi)
        _, lab_plot = labels.cols(lab_w, "*")
        n = len(wx["hours"])
        for i, t in enumerate(wx["hours"]):
            if t.hour % 6 == 0:
                x = lab_plot.x + lab_plot.w * i / max(1, n - 1)
                s.text(Box(int(x) - 15, lab_plot.y, 30, lab_plot.h), f"{t.hour}h", size=12, align="center")
    else:
        prog = (now - now.replace(hour=0, minute=0, second=0, microsecond=0)).seconds / 86400
        bl, bb = footer.inset(10, 18).cols(110, "*", gap=8)
        s.text(bl, ("journée " if lang == "fr" else "day ") + f"{prog * 100:.0f}%", size=16, valign="middle")
        s.bar(bb, prog)
    return s.image()


def _f(size, weight):
    from eink.layout import font
    return font(size, weight)


def _agenda_or_month(s, box, now, cfg, lang):
    evs = []
    if cfg.get("calendars"):
        try:
            evs = data.events(cfg["calendars"], days=7)
        except Exception as e:
            s.text(box, f"calendar: {e}", size=12, wrap=True)
            return
    if not evs:
        title, grid = box.rows(26, "*", gap=2)
        s.text(title, data.month_name(now, lang).capitalize() + f" {now.year}", size=18, weight="bold",
               align="center", valign="middle")
        names = ("L", "M", "M", "J", "V", "S", "D") if lang == "fr" else ("M", "T", "W", "T", "F", "S", "S")
        s.month(grid, now.date(), weekday_names=names)
        return
    title, rest = box.rows(24, "*", gap=4)
    s.text(title, "Agenda", size=18, weight="bold", valign="middle")
    y = rest.y
    last_day = None
    for ev in evs:
        d = ev["start"].date()
        if d != last_day:
            if y + 18 > rest.bottom:
                break
            label = ("Aujourd'hui" if lang == "fr" else "Today") if d == now.date() else \
                data.day_name(d, lang, short=True).capitalize() + f" {d.day}"
            s.text(Box(rest.x, y, rest.w, 16), label, size=13, weight="bold")
            y += 17
            last_day = d
        if y + 18 > rest.bottom:
            break
        when = "" if ev["all_day"] else ev["start"].strftime("%H:%M") + " "
        s.text(Box(rest.x, y, rest.w, 17), when + ev["title"], size=14)
        y += 18
