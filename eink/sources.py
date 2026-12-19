"""Load anything displayable into an Animation (a list of frames + per-frame durations).

Supported inputs to `load(spec)`:
  - PIL Image                               -> 1 frame
  - image file (png, jpg, bmp, webp, ...)   -> 1 frame
  - animated GIF / APNG / WebP              -> all frames with their durations
  - directory of images                     -> frames in natural sort order
  - glob pattern ("frames/*.png")           -> same
  - .json / .json.gz frame dumps:
      {"frames": [[[value, run], ...], ...]}          row-major RLE
      {"frames": [["0101...", ... 300 rows], ...]}   grid of digit strings
      {"frames": [[[0,1,...], ...], ...]}             grid of int rows
    legend 0 = black, 1 = white (override with "legend": {"0": "white"});
    durations from frame_duration_ms / frame_ms / duration_ms.
  - "script.py:function" or "pkg.module:function" -> calls it; it may return an
    image, a list/iterable of images, a list of (image, ms) pairs, or an Animation.
    Without ":function", tries frames(), make_frames(), render().
  - any iterable of images / (image, ms) pairs
"""
import glob as _glob
import gzip
import importlib
import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import List, Optional

from PIL import Image, ImageSequence

from .render import W, H

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".ppm", ".pbm", ".pgm"}
DEFAULT_MS = 1000


@dataclass
class Animation:
    frames: List[Image.Image]
    durations: List[int] = field(default_factory=list)  # ms per frame
    name: str = ""

    def __post_init__(self):
        if not self.durations:
            self.durations = [DEFAULT_MS] * len(self.frames)
        if len(self.durations) != len(self.frames):
            raise ValueError("frames and durations differ in length")

    def __len__(self):
        return len(self.frames)

    @property
    def is_still(self):
        return len(self.frames) == 1


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def _from_image_file(path):
    img = Image.open(path)
    n = getattr(img, "n_frames", 1)
    if n <= 1:
        img.load()
        return Animation([img], name=os.path.basename(path))
    frames, durs = [], []
    for f in ImageSequence.Iterator(img):
        frames.append(f.convert("RGBA"))
        durs.append(int(f.info.get("duration") or img.info.get("duration") or 100))
    return Animation(frames, durs, os.path.basename(path))


def _from_paths(paths, name):
    paths = sorted((p for p in paths if os.path.splitext(p)[1].lower() in IMAGE_EXTS), key=_natural_key)
    if not paths:
        raise ValueError(f"No images found for {name}")
    frames = []
    for p in paths:
        im = Image.open(p)
        im.load()
        frames.append(im)
    return Animation(frames, name=name)


def _grid_to_image(rows, black_value):
    """rows: list of str ('0101..') or list of int lists; 1-bit with given black value."""
    h = len(rows)
    w = len(rows[0])
    img = Image.new("1", (w, h), 1)
    px = []
    for row in rows:
        px.extend(0 if int(v) == black_value else 255 for v in row)
    img.putdata(px)
    return img


def _rle_to_image(runs, w, h, black_value):
    data = bytearray()
    for value, n in runs:
        data.extend((0 if value == black_value else 255,) * n)
    if len(data) != w * h:
        raise ValueError(f"RLE frame has {len(data)} pixels, expected {w * h}")
    return Image.frombytes("L", (w, h), bytes(data)).convert("1", dither=Image.NONE)


def _from_json(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as f:
        doc = json.load(f)
    frames_raw = doc["frames"] if isinstance(doc, dict) else doc
    meta = doc if isinstance(doc, dict) else {}
    w, h = meta.get("width", W), meta.get("height", H)
    legend = {str(k): str(v).lower() for k, v in (meta.get("legend") or {}).items()}
    black_value = 1 if legend.get("1") == "black" or legend.get("0") == "white" else 0
    ms = meta.get("frame_duration_ms") or meta.get("frame_ms") or meta.get("duration_ms") or DEFAULT_MS

    frames = []
    for fr in frames_raw:
        if isinstance(fr, dict):  # {"rle"/"grid": ...}
            fr = fr.get("rle") or fr.get("grid") or fr.get("rows")
        first = fr[0]
        if isinstance(first, str):
            frames.append(_grid_to_image(fr, black_value))
        elif "rle" in str(meta.get("format", "")).lower() or (
                isinstance(first, (list, tuple)) and len(first) == 2 and w != 2):
            frames.append(_rle_to_image(fr, w, h, black_value))
        else:
            frames.append(_grid_to_image(fr, black_value))
    durs = meta.get("durations") or [int(ms)] * len(frames)
    return Animation(frames, list(durs), os.path.basename(path))


def _import_target(target):
    if ".py" in target.split(":")[0]:
        path, _, func = target.partition(":")
        path = os.path.abspath(os.path.expanduser(path))
        mod_name = "eink_user_" + re.sub(r"\W", "_", os.path.splitext(os.path.basename(path))[0])
        spec = importlib.util.spec_from_file_location(mod_name, path)
        mod = importlib.util.module_from_spec(spec)
        # Let the script import its siblings and resolve paths relative to itself.
        sys.path.insert(0, os.path.dirname(path))
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.path.remove(os.path.dirname(path))
    else:
        modname, _, func = target.partition(":")
        mod = importlib.import_module(modname)
    if not func:
        for cand in ("frames", "make_frames", "render"):
            if callable(getattr(mod, cand, None)):
                func = cand
                break
        else:
            raise ValueError(f"{target}: no frames()/make_frames()/render() function; use file.py:function")
    return getattr(mod, func), f"{os.path.basename(target.split(':')[0])}:{func}"


def _from_value(value, name=""):
    if isinstance(value, Animation):
        return value
    if isinstance(value, Image.Image):
        return Animation([value], name=name)
    frames, durs = [], []
    for item in value:
        if isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], Image.Image):
            frames.append(item[0])
            durs.append(int(item[1]))
        else:
            frames.append(item)
            durs.append(DEFAULT_MS)
    if not frames:
        raise ValueError(f"{name or 'source'} produced no frames")
    return Animation(frames, durs, name)


def load(spec, call_args=()):
    """Load an Animation from a path, pattern, 'script.py:func', image, or iterable."""
    if not isinstance(spec, str):
        return _from_value(spec)
    path = os.path.expanduser(spec)
    if os.path.isdir(path):
        return _from_paths([os.path.join(path, p) for p in os.listdir(path)], os.path.basename(path.rstrip("/")))
    if path.endswith(".json") or path.endswith(".json.gz"):
        return _from_json(path)
    if os.path.splitext(path)[1].lower() in IMAGE_EXTS and os.path.isfile(path):
        return _from_image_file(path)
    if ":" in spec or spec.endswith(".py"):
        fn, name = _import_target(spec)
        return _from_value(fn(*call_args), name)
    matches = _glob.glob(path)
    if matches:
        return _from_paths(matches, spec)
    raise ValueError(f"Don't know how to display {spec!r}")


def frame_ms(anim: Animation, fps: Optional[float]) -> List[int]:
    if fps:
        return [int(1000 / fps)] * len(anim)
    return anim.durations
