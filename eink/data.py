"""Data sources for dashboards: config, weather (Open-Meteo, no API key), calendar (.ics).

Config lives in ~/.config/eink/config.json (never in the repo), e.g.:
  {"city": "Lyon", "lang": "fr", "units": "celsius",
   "calendars": ["https://calendar.google.com/calendar/ical/.../basic.ics", "~/cal.ics"]}
`city` is geocoded once and cached as lat/lon in the same file.
"""
import datetime as dt
import hashlib
import json
import os
import time
import urllib.parse
import urllib.request

CONFIG_PATH = os.path.expanduser("~/.config/eink/config.json")
CACHE_DIR = os.path.expanduser("~/.cache/eink")
USER_AGENT = "eink-dashboard/0.2"

# ---------- config ----------


def load_config():
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.chmod(tmp, 0o600)  # may hold private calendar URLs
    os.replace(tmp, CONFIG_PATH)


# ---------- http with a small disk cache ----------


def _key(url):
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def fetch_json(url, max_age=600):
    os.makedirs(CACHE_DIR, exist_ok=True)
    key = os.path.join(CACHE_DIR, _key(url) + ".json")
    if os.path.exists(key) and time.time() - os.path.getmtime(key) < max_age:
        with open(key) as f:
            return json.load(f)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.load(r)
    except OSError:
        if os.path.exists(key):  # offline: serve stale data rather than nothing
            with open(key) as f:
                return json.load(f)
        raise
    with open(key, "w") as f:
        json.dump(data, f)
    return data


# ---------- weather ----------

WMO = {  # Open-Meteo weather codes -> (icon, English, French)
    0: ("sun", "Clear", "Dégagé"), 1: ("sun", "Mostly clear", "Peu nuageux"),
    2: ("partly", "Partly cloudy", "Éclaircies"), 3: ("cloud", "Overcast", "Couvert"),
    45: ("fog", "Fog", "Brouillard"), 48: ("fog", "Freezing fog", "Brouillard givrant"),
    51: ("drizzle", "Light drizzle", "Bruine"), 53: ("drizzle", "Drizzle", "Bruine"),
    55: ("drizzle", "Heavy drizzle", "Forte bruine"), 56: ("drizzle", "Freezing drizzle", "Bruine verglaçante"),
    57: ("drizzle", "Freezing drizzle", "Bruine verglaçante"),
    61: ("rain", "Light rain", "Pluie faible"), 63: ("rain", "Rain", "Pluie"), 65: ("rain", "Heavy rain", "Forte pluie"),
    66: ("rain", "Freezing rain", "Pluie verglaçante"), 67: ("rain", "Freezing rain", "Pluie verglaçante"),
    71: ("snow", "Light snow", "Neige faible"), 73: ("snow", "Snow", "Neige"), 75: ("snow", "Heavy snow", "Forte neige"),
    77: ("snow", "Snow grains", "Grésil"), 80: ("rain", "Showers", "Averses"), 81: ("rain", "Showers", "Averses"),
    82: ("rain", "Violent showers", "Fortes averses"), 85: ("snow", "Snow showers", "Averses de neige"),
    86: ("snow", "Snow showers", "Averses de neige"), 95: ("storm", "Thunderstorm", "Orage"),
    96: ("storm", "Thunderstorm, hail", "Orage, grêle"), 99: ("storm", "Thunderstorm, hail", "Orage, grêle"),
}


def wmo_icon(code, is_day=True):
    icon = WMO.get(code, ("cloud",))[0]
    if not is_day and icon == "sun":
        return "moon"
    return icon


def wmo_label(code, lang="en"):
    entry = WMO.get(code, ("cloud", "?", "?"))
    return entry[2] if lang == "fr" else entry[1]


def geocode(city, lang="en"):
    q = urllib.parse.urlencode({"name": city, "count": 1, "language": lang, "format": "json"})
    res = fetch_json(f"https://geocoding-api.open-meteo.com/v1/search?{q}", max_age=30 * 86400)
    if not res.get("results"):
        raise ValueError(f"City not found: {city}")
    r = res["results"][0]
    return {"lat": r["latitude"], "lon": r["longitude"], "name": r["name"], "tz": r.get("timezone", "auto")}


def location(cfg=None):
    """lat/lon/name from config, geocoding `city` once and caching it."""
    cfg = cfg if cfg is not None else load_config()
    if "lat" in cfg and "lon" in cfg:
        return {"lat": cfg["lat"], "lon": cfg["lon"], "name": cfg.get("place") or cfg.get("city", "")}
    if cfg.get("city"):
        loc = geocode(cfg["city"], cfg.get("lang", "en"))
        cfg.update(lat=loc["lat"], lon=loc["lon"], place=loc["name"])
        save_config(cfg)
        return {"lat": loc["lat"], "lon": loc["lon"], "name": loc["name"]}
    return None


def weather(lat, lon, units="celsius", max_age=600):
    """Current conditions, today's range, next 24 h of hourly temps/precip, next days."""
    q = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "temperature_unit": units,
        "current": "temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m,relative_humidity_2m",
        "hourly": "temperature_2m,precipitation_probability,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
        "forecast_days": 4,
    })
    raw = fetch_json(f"https://api.open-meteo.com/v1/forecast?{q}", max_age=max_age)
    cur, hourly, daily = raw["current"], raw["hourly"], raw["daily"]
    now = dt.datetime.fromisoformat(cur["time"])
    times = [dt.datetime.fromisoformat(t) for t in hourly["time"]]
    start = next((i for i, t in enumerate(times) if t >= now.replace(minute=0)), 0)
    sl = slice(start, start + 24)
    return {
        "time": now,
        "temp": cur["temperature_2m"], "feels": cur["apparent_temperature"],
        "code": cur["weather_code"], "is_day": bool(cur["is_day"]),
        "wind": cur["wind_speed_10m"], "humidity": cur["relative_humidity_2m"],
        "min": daily["temperature_2m_min"][0], "max": daily["temperature_2m_max"][0],
        "rain_chance": daily["precipitation_probability_max"][0],
        "sunrise": dt.datetime.fromisoformat(daily["sunrise"][0]),
        "sunset": dt.datetime.fromisoformat(daily["sunset"][0]),
        "hours": times[sl],
        "hourly_temp": hourly["temperature_2m"][sl],
        "hourly_rain": hourly["precipitation_probability"][sl],
        "hourly_code": hourly["weather_code"][sl],
        "days": [{"date": dt.date.fromisoformat(d), "code": c, "min": lo, "max": hi}
                 for d, c, lo, hi in zip(daily["time"], daily["weather_code"],
                                         daily["temperature_2m_min"], daily["temperature_2m_max"])],
    }


# ---------- calendar ----------


def _read_ics(src, max_age=900):
    src = os.path.expanduser(src)
    if os.path.exists(src):
        with open(src, "rb") as f:
            return f.read()
    url = src.replace("webcal://", "https://", 1)
    os.makedirs(CACHE_DIR, exist_ok=True)
    key = os.path.join(CACHE_DIR, _key(url) + ".ics")
    if os.path.exists(key) and time.time() - os.path.getmtime(key) < max_age:
        with open(key, "rb") as f:
            return f.read()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
    except OSError:
        if os.path.exists(key):
            with open(key, "rb") as f:
                return f.read()
        raise
    with open(key, "wb") as f:
        f.write(data)
    return data


def events(sources=None, days=7, start=None):
    """Upcoming events from .ics files/URLs (recurrences expanded), sorted.
    Returns dicts: {start: datetime, end: datetime, all_day: bool, title: str}.
    Needs `pip install icalendar recurring-ical-events`."""
    sources = sources if sources is not None else load_config().get("calendars", [])
    if not sources:
        return []
    import icalendar
    import recurring_ical_events

    start = start or dt.datetime.now().astimezone()
    end = start + dt.timedelta(days=days)
    out = []
    for src in sources:
        cal = icalendar.Calendar.from_ical(_read_ics(src))
        for ev in recurring_ical_events.of(cal).between(start, end):
            s, e = ev["DTSTART"].dt, (ev.get("DTEND") or ev["DTSTART"]).dt
            all_day = not isinstance(s, dt.datetime)
            if all_day:
                s = dt.datetime.combine(s, dt.time()).astimezone()
                e = dt.datetime.combine(e, dt.time()).astimezone()
            else:
                s, e = s.astimezone(), e.astimezone()
            out.append({"start": s, "end": e, "all_day": all_day, "title": str(ev.get("SUMMARY", "(no title)"))})
    out.sort(key=lambda x: (x["start"], not x["all_day"]))
    return out


# ---------- i18n ----------

DAYS = {"en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "fr": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]}
MONTHS = {"en": ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                 "October", "November", "December"],
          "fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
                 "octobre", "novembre", "décembre"]}


def day_name(d, lang="en", short=False):
    n = DAYS.get(lang, DAYS["en"])[d.weekday()]
    return n[:3] if short else n


def month_name(d, lang="en", short=False):
    n = MONTHS.get(lang, MONTHS["en"])[d.month - 1]
    return n[:3] if short else n


def long_date(d, lang="en"):
    if lang == "fr":
        return f"{day_name(d, 'fr').capitalize()} {d.day} {month_name(d, 'fr')}"
    return f"{day_name(d)}, {month_name(d)} {d.day}"
