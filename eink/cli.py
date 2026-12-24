"""eink: put anything on the CrowPanel e-paper.

  eink show photo.jpg                       still image (dithered, letterboxed)
  eink show anim.gif --loop                 animation, forever
  eink show frames_dir/ --fps 1             folder of frames
  eink show "frames/*.png"                  glob
  eink show frames_rle.json --loop 3        JSON frame dump (RLE or grid)
  eink show gen.py:make_frames --step 2     frames from a Python function
  eink show X --preview out.gif             render to a file instead of the panel
  eink show my_dash.py --every 60           re-render a Python render() every minute (live)
  eink dash [home] [--preview out.png]      built-in live dashboard (clock, weather, agenda)
  eink sim [village|civ] [--seed 7]         autonomous civilisation, ~1 frame/s, forever
                                            (village: prints a phone remote URL; --web-port N, --no-web)
  eink config --city Lyon --lang fr         dashboard settings (~/.config/eink/config.json)
  eink text "Hello\\nworld" [--size 40] [--align left]
  eink clear | sleep | ping
  eink wifi [SSID] [--ask] | --forget       (USB; default: this computer's network + saved password)

Transport: Wi-Fi (crowpanel.local:3333) if reachable, else USB. Force with
--host HOST[:PORT] / env EPD_HOST, or --usb.
"""
import argparse
import json
import os
import sys
import threading
import time

from PIL import Image

from .display import Display
from .player import live, play, prepare
from .render import render_text
from .sources import Animation, load


def _connect(a):
    return Display(a.port, host=a.host, usb=a.usb)


def _preview(anim, path):
    if len(anim) == 1 or not path.lower().endswith((".gif", ".png", ".webp")):
        anim.frames[0].save(path)
    else:
        first, rest = anim.frames[0].convert("L"), [f.convert("L") for f in anim.frames[1:]]
        first.save(path, save_all=True, append_images=rest, duration=anim.durations, loop=0)
    print(f"preview: {len(anim)} frame(s) -> {path}")


def _run_live(a, source, label):
    d = _connect(a)
    print(f"{label}: live every {a.every}s via {d.transport} (Ctrl-C to stop)")

    def on_update(r):
        stamp = time.strftime("%H:%M:%S")
        if isinstance(r, Exception):
            print(f"  {stamp} error: {r} (will retry)")
        else:
            print(f"  {stamp} updated ({'full' if r else 'partial'})")

    try:
        live(d, lambda: load(source), every=a.every, full_every=a.full_every, on_update=on_update,
             fit=a.fit, dither=not a.no_dither, invert=a.invert)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        d.close()


def cmd_show(a):
    if a.every:
        return _run_live(a, a.source, a.source)
    anim = load(a.source)
    loop = True if a.loop == -1 else (a.loop or False)
    anim = prepare(anim, fit=a.fit, dither=not a.no_dither, invert=a.invert, step=a.step, fps=a.fps)
    if a.rotate:
        anim = Animation([f.rotate(a.rotate) for f in anim.frames], anim.durations, anim.name)
    if a.preview:
        return _preview(anim, a.preview)
    d = _connect(a)
    kind = "image" if anim.is_still else f"{len(anim)} frames"
    print(f"{anim.name or a.source}: {kind} via {d.transport}" + (" (Ctrl-C to stop)" if loop else ""))
    partial = (not a.full) and not (anim.is_still and not a.partial)

    def progress(i, n):
        if n > 1:
            sys.stdout.write(f"\r  frame {i + 1}/{n}  ")
            sys.stdout.flush()

    try:
        stats = play(d, anim, loop=loop, partial=partial, full_every=a.full_every,
                     on_frame=progress, prepared=True)
        print(("\n" if len(anim) > 1 else "") + str(stats))
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        d.close()


DASH_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboards")


def cmd_dash(a):
    name = a.name
    path = name if name.endswith(".py") else os.path.join(DASH_DIR, name + ".py")
    if not os.path.exists(path):
        avail = sorted(f[:-3] for f in os.listdir(DASH_DIR) if f.endswith(".py") and not f.startswith("_"))
        sys.exit(f"eink: no dashboard {name!r}; available: {', '.join(avail)}")
    source = path + ":render"
    if a.preview:
        return _preview(Animation([load(source).frames[0]]), a.preview)
    if a.once:
        d = _connect(a)
        print(d.send_frame(prepare(load(source)).frames[0]), "via", d.transport)
        return
    _run_live(a, source, f"dashboard {name}")


def _start_web(a, world, d):
    """Phone remote for sims that have controls; None if unavailable (the sim runs without it)."""
    if a.no_web or not hasattr(world, "give_aids"):
        return None
    try:
        from .webapp import WebApp
        peer = d.t.where.rsplit(":", 1)[0] if d.t.name == "wifi" else None
        web = WebApp(a.web_port, peer=peer, speed=a.speed)
        web.apply(world)
    except Exception as e:
        print(f"  phone remote not started: {e}")
        return None
    print(f"  phone remote: {web.url}  (phone on the same Wi-Fi)" if web.ip else
          f"  phone remote on port {web.port}, but no local network address was found")
    return web


def _panel_io(web, world, fn):
    """Run a blocking panel call; the phone remote keeps being answered meanwhile."""
    if web is None:
        return fn()
    err = []

    def run():
        try:
            fn()
        except Exception as e:
            err.append(e)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    while t.is_alive():
        web.apply(world)
        t.join(0.1)
    if err:
        raise err[0]


def cmd_sim(a):
    import importlib
    try:
        mod = importlib.import_module(f".sims.{a.name}", __package__)
    except ModuleNotFoundError:
        sys.exit(f"eink: no simulation {a.name!r}; available: village, civ")
    if a.speed is None:
        a.speed = getattr(mod, "TICKS_PER_FRAME", 3)
    world = mod.World(seed=a.seed)
    for _ in range(a.warmup):
        world.step()
    print(f"sim {a.name}: seed {world.seed}")
    if a.preview:
        frames = []
        for _ in range(a.frames):
            frames.append(world.render())
            for _ in range(a.speed):
                world.step()
        return _preview(Animation(frames, [int(a.interval * 1000)] * len(frames)), a.preview)
    d = _connect(a)
    print(f"  via {d.transport}, {a.speed} ticks/frame, full refresh every {a.full_every} frames (Ctrl-C to stop)")
    web = _start_web(a, world, d)

    def pause(seconds):
        web.wait(world, seconds) if web else time.sleep(seconds)

    since_full = None
    n = 0
    try:
        while True:
            t0 = time.time()
            if web and web.restarted:
                web.restarted = False
                since_full = None       # clean full refresh for the new world
                print(f"  {time.strftime('%H:%M:%S')} new world: seed {world.seed}")
            try:
                full = since_full is None or (a.full_every and since_full >= a.full_every)
                img = world.render()
                _panel_io(web, world, lambda: d.send_frame(img, partial=not full))
                since_full = 0 if full else since_full + 1
            except (ConnectionError, OSError, RuntimeError) as e:
                print(f"  {time.strftime('%H:%M:%S')} error: {e} (retrying)")
                pause(3)
                try:
                    _panel_io(web, world, d.reconnect)
                except Exception:
                    pass
                since_full = None
                continue
            for _ in range(web.speed if web else a.speed):
                if web:
                    web.apply(world)
                world.step()
            n += 1
            if a.verbose and n % 60 == 0:
                print("  " + world.stats()[:160])
            rest = a.interval - (time.time() - t0)
            if rest > 0:
                pause(rest)
    except KeyboardInterrupt:
        print(f"\nstopped at tick {world.tick}")
    finally:
        if web:
            web.close()
        d.close()


def cmd_config(a):
    from . import data
    cfg = data.load_config()
    changed = False
    if a.city:
        cfg = {k: v for k, v in cfg.items() if k not in ("lat", "lon", "place")}
        cfg["city"] = a.city
        loc = data.location(cfg)  # geocode now so typos show up immediately
        print(f"location: {loc['name']} ({loc['lat']:.2f}, {loc['lon']:.2f})")
        cfg = data.load_config()
    for key in ("lang", "units"):
        if getattr(a, key):
            cfg[key] = getattr(a, key)
            changed = True
    if a.add_calendar:
        cfg.setdefault("calendars", [])
        if a.add_calendar not in cfg["calendars"]:
            cfg["calendars"].append(a.add_calendar)
        changed = True
    if a.clear_calendars:
        cfg["calendars"] = []
        changed = True
    if changed:
        data.save_config(cfg)
    shown = dict(cfg)
    if shown.get("calendars"):  # private iCal URLs contain secrets: don't echo them in full
        shown["calendars"] = [c if not c.startswith(("http", "webcal")) else c[:40] + "…" for c in cfg["calendars"]]
    print(f"{data.CONFIG_PATH}:")
    print(json.dumps(shown, indent=2, ensure_ascii=False))


def cmd_text(a):
    text = sys.stdin.read() if a.text in (None, "-") else a.text
    img = render_text(text.replace("\\n", "\n"), a.size, a.align)
    if a.rotate:
        img = img.rotate(a.rotate)
    if a.preview:
        return _preview(Animation([img]), a.preview)
    d = _connect(a)
    t = time.time()
    print(f"{d.send_frame(img, partial=a.partial)}  via {d.transport}  ({time.time() - t:.1f}s)")


def cmd_simple(a):
    d = _connect(a)
    t = time.time()
    r = {"clear": d.clear, "sleep": d.sleep, "ping": d.ping}[a.cmd]()
    print(f"{r}  via {d.transport}  ({time.time() - t:.1f}s)")


def cmd_wifi(a):
    from . import wifi
    d = Display(a.port, usb=True)
    if a.forget:
        print("Forgetting Wi-Fi...")
        print(d.set_wifi(None, ""))
        return
    ssid = a.ssid or wifi.current_ssid()
    if not ssid:
        sys.exit("Couldn't tell which Wi-Fi network this computer is on: eink wifi \"Network name\"")
    print(f"Network: {ssid}" + ("" if a.ssid else " (this computer's)"))
    pw = None
    if not a.ask:
        print("Looking up the saved password (your computer may ask you to allow it)...")
        pw = wifi.saved_password(ssid)
    if not pw:
        pw = wifi.ask_password(ssid)
    if not pw:
        sys.exit("No password: run it in a terminal, or allow the keychain / fill in the dialog.")
    print("Connecting the board...")
    info = d.set_wifi(ssid, pw)
    del pw
    print(info)
    if "wifi=connected" not in info:
        sys.exit("The board couldn't join. Check the network is 2.4 GHz and the password is right "
                 "(eink wifi --ask to type it).")


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    g = common.add_argument_group("connection")
    g.add_argument("--host", help="Wi-Fi host[:port] (default crowpanel.local, or env EPD_HOST)")
    g.add_argument("--usb", action="store_true", help="force USB serial")
    g.add_argument("--port", help="USB serial device (default: auto)")

    render = argparse.ArgumentParser(add_help=False)
    r = render.add_argument_group("rendering")
    r.add_argument("--rotate", type=int, default=0, help="rotate degrees (e.g. 180)")
    r.add_argument("--preview", metavar="FILE", help="write PNG/GIF instead of sending")
    r.add_argument("--partial", action="store_true", help="fast refresh for a still image (may ghost)")

    ap = argparse.ArgumentParser(prog="eink", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("show", aliases=["image", "play"], parents=[common, render],
                       help="show an image, animation, folder, JSON dump or Python generator")
    s.add_argument("source")
    s.add_argument("--loop", type=int, nargs="?", const=-1, default=0, metavar="N",
                   help="loop forever, or N times")
    s.add_argument("--fps", type=float, help="override frame timing (panel max ~1 fps)")
    s.add_argument("--step", type=int, default=1, help="keep every Nth frame (faster motion)")
    s.add_argument("--fit", default="contain", choices=["contain", "cover", "stretch"])
    s.add_argument("--no-dither", action="store_true", help="hard threshold instead of dithering")
    s.add_argument("--invert", action="store_true")
    s.add_argument("--full", action="store_true", help="full refresh every frame (no ghosting, flashes)")
    s.add_argument("--full-every", type=int, default=600, metavar="N",
                   help="full refresh every N partials to clear ghosting (default 600 = ~10 min at 1 fps; 0 = never)")
    s.add_argument("--every", type=int, metavar="SEC",
                   help="live mode: re-load/re-render the source every SEC seconds (clock-aligned)")
    s.set_defaults(func=cmd_show)

    ds = sub.add_parser("dash", parents=[common, render], help="live dashboard (default: home)")
    ds.add_argument("name", nargs="?", default="home", help="built-in name or path to a .py with render()")
    ds.add_argument("--every", type=int, default=60, metavar="SEC")
    ds.add_argument("--once", action="store_true", help="render and send once, then exit")
    ds.add_argument("--full-every", type=int, default=60, metavar="N",
                    help="full refresh every N updates (default 60 = once an hour)")
    ds.set_defaults(func=cmd_dash, fit="contain", no_dither=False, invert=False)

    sm = sub.add_parser("sim", parents=[common], help="run an autonomous simulation on the panel")
    sm.add_argument("name", nargs="?", default="village", help="village (zoomed-in, default) or civ (map scale)")
    sm.add_argument("--seed", type=int, help="world seed (default: random)")
    sm.add_argument("--speed", type=int, help="simulation ticks per frame (default: per sim, 3 for village)")
    sm.add_argument("--interval", type=float, default=1.0, help="min seconds per frame (default 1)")
    sm.add_argument("--warmup", type=int, default=0, metavar="TICKS", help="simulate this many ticks before showing")
    sm.add_argument("--full-every", type=int, default=600, metavar="N",
                    help="full refresh every N frames to clear ghosting (default 600 = ~10 min; 0 = never)")
    sm.add_argument("--preview", metavar="FILE.gif", help="write an animated preview instead of sending")
    sm.add_argument("--frames", type=int, default=120, help="frames in the preview")
    sm.add_argument("--web-port", type=int, default=8080, metavar="N",
                    help="village: port of the phone remote (default 8080; the next free one if taken)")
    sm.add_argument("--no-web", action="store_true", help="village: don't start the phone remote")
    sm.add_argument("-v", "--verbose", action="store_true", help="print world stats every minute")
    sm.set_defaults(func=cmd_sim)

    c = sub.add_parser("config", help="dashboard settings")
    c.add_argument("--city", help="city for weather (geocoded via Open-Meteo)")
    c.add_argument("--lang", choices=["en", "fr"])
    c.add_argument("--units", choices=["celsius", "fahrenheit"])
    c.add_argument("--add-calendar", metavar="ICS", help=".ics file path or URL (e.g. Google 'secret iCal address')")
    c.add_argument("--clear-calendars", action="store_true")
    c.set_defaults(func=cmd_config)

    t = sub.add_parser("text", parents=[common, render], help="render text")
    t.add_argument("text", nargs="?", help="text, or - for stdin; \\n for new lines")
    t.add_argument("--size", type=int)
    t.add_argument("--align", default="center", choices=["center", "left"])
    t.set_defaults(func=cmd_text)

    for name in ("clear", "sleep", "ping"):
        sub.add_parser(name, parents=[common]).set_defaults(func=cmd_simple)

    w = sub.add_parser("wifi", parents=[common], help="set Wi-Fi credentials over USB")
    w.add_argument("ssid", nargs="?", help="network name (default: the one this computer is on)")
    w.add_argument("--ask", action="store_true", help="type the password instead of using the saved one")
    w.add_argument("--forget", action="store_true")
    w.set_defaults(func=cmd_wifi)
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        a.func(a)
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        sys.exit(f"eink: {e}")


if __name__ == "__main__":
    main()
