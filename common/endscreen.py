"""Standard 20 s YouTube end-screen canvas for long-form videos (1920x1080).

Layout (YouTube end-screen safe zones, 16:9 video elements + round subscribe):
  * left 16:9 frame  -> next video 1
  * right 16:9 frame -> next video 2
  * centre circle    -> channel Subscribe button
The clickable elements themselves are added in YouTube Studio (Data API has no
end-screen support); this canvas only gives them a clean, framed background.

Usage: endscreen.py desfecho|curiouscanine OUT.png
"""
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1920, 1080
OUTRO_SECONDS = 20.0

FONT_DIRS = [
    Path("/usr/share/fonts/truetype/sand-box/google"),
    Path(__file__).resolve().parent.parent / "fonts",
]

THEMES = {
    "desfecho": {
        "top": "CONTINUE ASSISTINDO",
        "side": "PRÓXIMO VÍDEO",
        "center": "INSCREVA-SE",
        "brand": "O DESFECHO INESPERADO",
        "bg_center": (46, 16, 22),
        "bg_edge": (8, 5, 7),
        "accent": (214, 170, 92),      # warm gold
        "accent_soft": (150, 112, 60),
        "frame_fill": (22, 12, 15),
        "text": (246, 238, 226),
        "title_font": "Anton/Anton-Regular.ttf",
    },
    "curiouscanine": {
        "top": "KEEP WATCHING",
        "side": "WATCH NEXT",
        "center": "SUBSCRIBE",
        "brand": "CURIOUS CANINE FACTS",
        "bg_center": (18, 52, 58),
        "bg_edge": (5, 14, 17),
        "accent": (255, 196, 64),      # warm amber
        "accent_soft": (120, 170, 160),
        "frame_fill": (10, 30, 34),
        "text": (245, 248, 244),
        "title_font": "Anton/Anton-Regular.ttf",
    },
}

# Geometry (1920x1080). Side frames 16:9, centre circle between them.
BOX_W, BOX_H = 608, 342
BOX_Y = 372
LEFT_X = 92
RIGHT_X = W - 92 - BOX_W
CIRCLE_D = 330
CIRCLE_CX, CIRCLE_CY = W // 2, BOX_Y + BOX_H // 2


def _font(rel, size):
    for d in FONT_DIRS:
        p = d / rel
        if p.exists():
            return ImageFont.truetype(str(p), size)
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _label_font(size):
    return _font("Poppins/Poppins-SemiBold.ttf", size)


def _background(t):
    import numpy as np
    yy, xx = np.mgrid[0:H, 0:W].astype("float32")
    dx = (xx - W / 2) / (W / 2)
    dy = (yy - H / 2) / (H / 2)
    r = np.clip((dx ** 2 + dy ** 2) ** 0.5 / 1.25, 0, 1) ** 1.3
    c0 = np.array(t["bg_center"], "float32")
    c1 = np.array(t["bg_edge"], "float32")
    img = c0 * (1 - r[..., None]) + c1 * r[..., None]
    return Image.fromarray(img.astype("uint8"), "RGB")


def _center_text(d, cx, y, text, font, fill, spacing=0):
    if spacing:
        widths = [d.textlength(ch, font=font) for ch in text]
        total = sum(widths) + spacing * (len(text) - 1)
        x = cx - total / 2
        for ch, w in zip(text, widths):
            d.text((x, y), ch, font=font, fill=fill)
            x += w + spacing
        return
    w = d.textlength(text, font=font)
    d.text((cx - w / 2, y), text, font=font, fill=fill)


def _play_icon(d, cx, cy, size, color):
    s = size
    d.polygon([(cx - s * 0.42, cy - s * 0.55), (cx - s * 0.42, cy + s * 0.55), (cx + s * 0.58, cy)], fill=color)


def _bell_hint(d, cx, cy, r, color):
    # simple subscribe glyph: rounded badge with a play triangle (neutral, no YouTube logo)
    d.rounded_rectangle([cx - r, cy - r * 0.7, cx + r, cy + r * 0.7], radius=int(r * 0.32), outline=color, width=6)
    _play_icon(d, cx + r * 0.05, cy, r * 0.62, color)


def make_endscreen(channel):
    t = THEMES[channel]
    im = _background(t)
    # soft glow behind the centre circle
    glow = Image.new("L", (W, H), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse([CIRCLE_CX - 260, CIRCLE_CY - 260, CIRCLE_CX + 260, CIRCLE_CY + 260], fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(90))
    im = Image.composite(Image.new("RGB", (W, H), t["accent_soft"]), im, glow)
    d = ImageDraw.Draw(im)

    # side frames
    for x in (LEFT_X, RIGHT_X):
        d.rounded_rectangle([x, BOX_Y, x + BOX_W, BOX_Y + BOX_H], radius=18, fill=t["frame_fill"],
                            outline=t["accent"], width=6)
        _play_icon(d, x + BOX_W / 2, BOX_Y + BOX_H / 2, 70, tuple(int(c * 0.55) for c in t["accent"]))

    # centre circle
    r = CIRCLE_D // 2
    d.ellipse([CIRCLE_CX - r - 12, CIRCLE_CY - r - 12, CIRCLE_CX + r + 12, CIRCLE_CY + r + 12],
              outline=t["accent_soft"], width=3)
    d.ellipse([CIRCLE_CX - r, CIRCLE_CY - r, CIRCLE_CX + r, CIRCLE_CY + r], fill=t["frame_fill"],
              outline=t["accent"], width=7)
    _bell_hint(d, CIRCLE_CX, CIRCLE_CY, 78, tuple(int(c * 0.6) for c in t["accent"]))

    # top title + accent underline
    title_font = _font(t["title_font"], 104)
    _center_text(d, W / 2, 118, t["top"], title_font, t["text"], spacing=6)
    d.rounded_rectangle([W / 2 - 150, 262, W / 2 + 150, 270], radius=4, fill=t["accent"])

    # labels
    lf = _label_font(46)
    lab_y = BOX_Y + BOX_H + 40
    _center_text(d, LEFT_X + BOX_W / 2, lab_y, t["side"], lf, t["text"], spacing=4)
    _center_text(d, RIGHT_X + BOX_W / 2, lab_y, t["side"], lf, t["text"], spacing=4)
    cf = _label_font(46)
    _center_text(d, CIRCLE_CX, CIRCLE_CY + r + 44, t["center"], cf, t["accent"], spacing=4)

    # small brand line at the bottom
    bf = _label_font(30)
    _center_text(d, W / 2, H - 78, t["brand"], bf, t["accent_soft"], spacing=8)
    return im


if __name__ == "__main__":
    ch, dest = sys.argv[1], sys.argv[2]
    make_endscreen(ch).save(dest)
    print("endscreen", ch, dest)
