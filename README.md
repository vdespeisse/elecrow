# elecrow — drive a CrowPanel ESP32-S3 4.2" e-paper from the Mac

The board runs a tiny firmware (`firmware/`) that receives raw 400×300 1-bit frames over
Wi-Fi (TCP `crowpanel.local:3333`) or USB serial. Everything is rendered on the Mac by the
`eink` Python package.

## Setup

```bash
python3 -m venv .venv && .venv/bin/pip install -e . platformio
.venv/bin/pio run -d firmware -t upload        # flash (board on USB)
.venv/bin/eink wifi "Your SSID"                 # once, over USB; prompts for the password
```

## Use

```bash
eink show photo.jpg
eink show animation.gif --loop
eink show frames/ --fps 1
eink show frames.json.gz
eink show my_script.py:make_frames --step 2
eink text "Hello"
eink clear | sleep | ping
```

```python
import eink
eink.show("animation.gif", loop=True)
img, draw = eink.canvas(); draw.text((10, 10), "hi", font=eink.load_font(40), fill=0)
eink.show(img)
```

Panel: ~3.5 s full refresh, ~1 s partial (≈1 fps max for animations).

Hardware note: this unit's panel is a UC8276C (`GxEPD2_420_SE0420NQ04`), not the SSD1683 the
Elecrow docs mention, and the board needs GPIO41 and GPIO7 driven high to power it.
