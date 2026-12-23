"""Turning things into 400x300 1-bit images for the panel."""
from PIL import Image, ImageDraw, ImageFont, ImageOps

W, H = 400, 300
FRAME = W * H // 8
FONT_CANDIDATES = [  # macOS, Linux, Windows
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/SFNS.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def load_font(size, bold=False):
    for path in (BOLD_CANDIDATES if bold else []) + FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)  # Pillow >= 10.1: scalable built-in font
    except TypeError:
        return ImageFont.load_default()


def canvas():
    """A blank white 400x300 1-bit image and a drawer for it (fill=0 is black)."""
    img = Image.new("1", (W, H), 1)
    return img, ImageDraw.Draw(img)


def to_1bit(img, dither=True, fit="contain", invert=False):
    """Any PIL image -> 400x300 mode '1' image. Transparent areas become white.

    fit: 'contain' (letterbox on white), 'cover' (crop to fill), 'stretch'.
    Images already 400x300 in mode '1' are returned as-is (unless invert).
    """
    if img.mode == "1" and img.size == (W, H) and not invert:
        return img
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, img)
    img = img.convert("L")
    if img.size != (W, H):
        # Upscale small pixel art with nearest neighbour so it stays crisp.
        pixel_art = img.width <= W // 2 and img.height <= H // 2
        resample = Image.NEAREST if pixel_art else Image.LANCZOS
        if fit == "cover":
            img = ImageOps.fit(img, (W, H), resample)
        elif fit == "stretch":
            img = img.resize((W, H), resample)
        else:
            scale = min(W / img.width, H / img.height)
            if pixel_art:
                scale = max(1, int(scale))  # integer scaling keeps pixels square
            img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), resample)
            bg = Image.new("L", (W, H), 255)
            bg.paste(img, ((W - img.width) // 2, (H - img.height) // 2))
            img = bg
    if invert:
        img = ImageOps.invert(img)
    if dither:
        return img.convert("1")  # Floyd-Steinberg
    return img.point(lambda p: 255 if p > 128 else 0, mode="1")


def wrap(draw, text, font, max_w):
    lines = []
    for para in text.split("\n"):
        words, cur = para.split(" "), ""
        for w in words:
            trial = (cur + " " + w).strip()
            if draw.textlength(trial, font=font) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def render_text(text, size=None, align="center", margin=16):
    """Render text; if size is None, pick the largest size that fits."""
    img, d = canvas()
    sizes = [size] if size else range(120, 9, -2)
    for s in sizes:
        font = load_font(s)
        lines = wrap(d, text, font, W - 2 * margin)
        lh = int(s * 1.2)
        if len(lines) * lh <= H - 2 * margin or size:
            break
    y = (H - len(lines) * lh) // 2 if align == "center" else margin
    for line in lines:
        lw = d.textlength(line, font=font)
        x = (W - lw) / 2 if align == "center" else margin
        d.text((x, y), line, font=font, fill=0)
        y += lh
    return img


def pack(img):
    """mode '1' 400x300 -> 15000 bytes, MSB first, 1 = black."""
    assert img.size == (W, H), img.size
    raw = ImageOps.invert(img.convert("L")).convert("1").tobytes()  # PIL '1': bit set = white
    assert len(raw) == FRAME
    return raw
