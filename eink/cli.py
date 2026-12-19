"""eink: put anything on the CrowPanel e-paper.

  eink show photo.jpg                       still image (dithered, letterboxed)
  eink show anim.gif --loop                 animation, forever
  eink show frames_dir/ --fps 1             folder of frames
  eink show "frames/*.png"                  glob
  eink show frames_rle.json --loop 3        JSON frame dump (RLE or grid)
  eink show gen.py:make_frames --step 2     frames from a Python function
  eink show X --preview out.gif             render to a file instead of the panel
  eink text "Hello\\nworld" [--size 40] [--align left]
  eink clear | sleep | ping
  eink wifi "SSID" | eink wifi --forget     (USB; prompts for password)

Transport: Wi-Fi (crowpanel.local:3333) if reachable, else USB. Force with
--host HOST[:PORT] / env EPD_HOST, or --usb.
"""
import argparse
import sys
import time

from PIL import Image

from .display import Display
from .player import play, prepare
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


def cmd_show(a):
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
    import getpass
    if not a.forget and not a.ssid:
        sys.exit("usage: eink wifi SSID   (or --forget)")
    pw = "" if a.forget else getpass.getpass(f"Password for '{a.ssid}': ")
    d = Display(a.port, usb=True)
    print("Forgetting Wi-Fi..." if a.forget else "Connecting...")
    print(d.set_wifi(None if a.forget else a.ssid, pw))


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
    s.add_argument("--full-every", type=int, default=40, metavar="N",
                   help="full refresh every N partials to clear ghosting (0 = never)")
    s.set_defaults(func=cmd_show)

    t = sub.add_parser("text", parents=[common, render], help="render text")
    t.add_argument("text", nargs="?", help="text, or - for stdin; \\n for new lines")
    t.add_argument("--size", type=int)
    t.add_argument("--align", default="center", choices=["center", "left"])
    t.set_defaults(func=cmd_text)

    for name in ("clear", "sleep", "ping"):
        sub.add_parser(name, parents=[common]).set_defaults(func=cmd_simple)

    w = sub.add_parser("wifi", parents=[common], help="set Wi-Fi credentials over USB")
    w.add_argument("ssid", nargs="?")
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
