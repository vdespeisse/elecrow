"""Render anything on the CrowPanel ESP32-S3 4.2" e-paper (400x300, black/white).

    import eink
    eink.show("photo.jpg")                         # still image
    eink.show("anim.gif", loop=True)               # animation
    eink.show(my_pil_image)                        # any PIL image
    eink.show([img1, img2, (img3, 2000)], loop=3)  # frames, optional per-frame ms

    with eink.Display() as d:                      # keep one connection for many updates
        img, draw = eink.canvas()
        draw.text((10, 10), "hi", font=eink.load_font(40), fill=0)
        d.show(img, partial=True)
"""
from .display import Display, EPD
from .player import PlayStats, play, prepare, show
from .render import FRAME, H, W, canvas, load_font, pack, render_text, to_1bit
from .sources import Animation, load

__all__ = ["Display", "EPD", "show", "play", "prepare", "PlayStats", "load", "Animation",
           "canvas", "load_font", "render_text", "to_1bit", "pack", "W", "H", "FRAME"]
