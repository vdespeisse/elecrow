"""Play an Animation on the display at a pace the e-paper can follow."""
import time
from dataclasses import dataclass
from typing import Callable, Optional

from PIL import ImageChops

from .render import to_1bit
from .sources import Animation, frame_ms, load


@dataclass
class PlayStats:
    shown: int = 0
    full_refreshes: int = 0
    seconds: float = 0.0
    avg_refresh_ms: float = 0.0

    def __str__(self):
        fps = self.shown / self.seconds if self.seconds else 0
        return (f"{self.shown} frames in {self.seconds:.1f}s ({fps:.2f} fps), "
                f"{self.full_refreshes} full refreshes, avg send+refresh {self.avg_refresh_ms:.0f} ms")


def prepare(anim: Animation, fit="contain", dither=True, invert=False, step=1, fps=None):
    """Convert frames to panel format, subsample, and merge consecutive duplicates."""
    durs = frame_ms(anim, fps)
    frames, out_durs = [], []
    for i in range(0, len(anim), max(1, step)):
        img = to_1bit(anim.frames[i], dither=dither, fit=fit, invert=invert)
        ms = sum(durs[i:i + step])
        if frames and ImageChops.difference(frames[-1], img).getbbox() is None:
            out_durs[-1] += ms
            continue
        frames.append(img)
        out_durs.append(ms)
    return Animation(frames, out_durs, anim.name)


def play(display, anim: Animation, loop=False, partial=True, full_every=600,
         on_frame: Optional[Callable[[int, int], None]] = None, prepared=False, **prep):
    """Show every frame; honour durations as a minimum (the panel needs ~0.8s per partial).

    loop: False = once, True = forever, int = number of loops.
    partial: use fast partial refreshes after the first full one.
    full_every: do a full (flashing) refresh every N partials to clear ghosting; 0 = never.
    """
    if not prepared:
        anim = prepare(anim, **prep)
    stats = PlayStats()
    t_start = time.time()
    refresh_total = 0.0
    since_full = None  # None -> first frame is a full refresh
    loops = 0
    while True:
        for i, (img, ms) in enumerate(zip(anim.frames, anim.durations)):
            t0 = time.time()
            full = (not partial) or since_full is None or (full_every and since_full >= full_every)
            display.send_frame(img, partial=not full)
            if full:
                since_full = 0
                stats.full_refreshes += 1
            else:
                since_full += 1
            spent = time.time() - t0
            refresh_total += spent
            stats.shown += 1
            if on_frame:
                on_frame(i, len(anim))
            if len(anim) > 1:
                remaining = ms / 1000 - spent
                if remaining > 0:
                    time.sleep(remaining)
        loops += 1
        if len(anim) <= 1 or loop is False or (loop is not True and loops >= int(loop)):
            break
    stats.seconds = time.time() - t_start
    stats.avg_refresh_ms = 1000 * refresh_total / max(1, stats.shown)
    return stats


def show(spec, display=None, **kwargs):
    """One-liner: eink.show("anim.gif", loop=True) / eink.show(pil_image)."""
    from .display import Display
    own = display is None
    display = display or Display()
    try:
        anim = load(spec)
        if anim.is_still:
            kwargs.setdefault("partial", False)
        return play(display, anim, **kwargs)
    finally:
        if own:
            display.close()


def live(display, render, every=60, align=True, full_every=60, on_update=None, **prep):
    """Re-render and show forever: render() -> image (or anything load() accepts).

    every: seconds between renders; align: wake on wall-clock boundaries (e.g. top of the minute).
    Unchanged frames are not re-sent. Partial refreshes, with a full one every `full_every` updates.
    """
    since_full = None
    last = None
    while True:
        try:
            out = render()
            anim = load(out) if not hasattr(out, "mode") else Animation([out])
            img = prepare(anim, **prep).frames[0]
            if last is None or ImageChops.difference(last, img).getbbox() is not None:
                full = since_full is None or (full_every and since_full >= full_every)
                display.send_frame(img, partial=not full)
                since_full = 0 if full else since_full + 1
                last = img
                if on_update:
                    on_update(full)
        except (ConnectionError, OSError, RuntimeError) as e:
            # Keep going across Wi-Fi drops / board restarts: reconnect next round.
            if on_update:
                on_update(e)
            try:
                display.reconnect()
                since_full = None
                last = None
            except Exception:
                pass
        now = time.time()
        time.sleep(every - (now % every) if align else every)
