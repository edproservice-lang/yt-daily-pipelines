#!/usr/bin/env python3
"""thumb.jpg + meta.json. Usage: finish.py OUTDIR"""
import json, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
out = Path(sys.argv[1]); ep = json.loads((out/"episode.json").read_text()); tm = json.loads((out/"timings.json").read_text())
import os
VIDEO = Path(os.environ.get("NOVELA_VIDEO_OUT", str(out/"video.mp4")))
FONT = "/usr/share/fonts/truetype/sand-box/google/Anton/Anton-Regular.ttf"
im = Image.open(out/"images"/"thumb_src.png").convert("RGB"); w0, h0 = im.size
im = im.crop((int(w0*.03), int(h0*.03), int(w0*.97), int(h0*.97))).resize((1280, 720), Image.LANCZOS)
im = im.filter(ImageFilter.UnsharpMask(2, 80, 2)); im = ImageEnhance.Contrast(im).enhance(1.12); im = ImageEnhance.Color(im).enhance(1.1)
grad = Image.new("L", (1, 720)); [grad.putpixel((0, y), int(235 * max(0, (y - 330) / 390) ** 1.3)) for y in range(720)]
im = Image.composite(Image.new("RGB", im.size, (0, 0, 0)), im, grad.resize(im.size))
d = ImageDraw.Draw(im)
lines = [l.strip() for l in ep["thumbnail_text"].replace("\n", "|").split("|") if l.strip()][:2]
colors = [(255, 255, 255), (255, 214, 0)]
size = 96
while size > 40:
    f = ImageFont.truetype(FONT, size)
    if all(d.textbbox((0, 0), l, font=f, stroke_width=7)[2] < 1200 for l in lines): break
    size -= 4
y = 700 - sum(d.textbbox((0, 0), l, font=f, stroke_width=7)[3] + 6 for l in lines)
for l, c in zip(lines, colors):
    bb = d.textbbox((0, 0), l, font=f, stroke_width=7)
    d.text(((1280 - bb[2]) // 2, y), l, font=f, fill=c, stroke_width=7, stroke_fill=(0, 0, 0)); y += bb[3] + 6
im.save(out/"thumb.jpg", "JPEG", quality=92)
dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(VIDEO)], capture_output=True, text=True).stdout or 0)
desc = ep["description"].strip()
word = tm["cta_word"]
desc += f"\n\nVocê assistiu até o fim? Comente a palavra \"{word}\" aqui embaixo! 🔔 Ative o sininho para não perder as próximas histórias."
meta = {"title": ep["title"], "description": desc, "tags": ep["tags"], "cta_word": word, "cta_seconds": [tm["cta_start"], tm["cta_end"]],
        "duration_seconds": round(dur, 2), "video": str(VIDEO), "thumbnail": str(out/"thumb.jpg"),
        "voice": f"Gemini TTS {tm.get('engine')} voice {tm.get('voice')}", "images": "RealVisXL V4.0 Lightning (local, CPU)",
        "music": "FreePD CC0 1.0 (Kevin MacLeod / Frank Nora tracks, /workspace/ped-grokbot/music/LICENSES.md)",
        "fiction": True, "channel": "O Desfecho Inesperado", "end_screen_safe_last_seconds": 20}
(out/"meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
print("thumb+meta ok", round(dur, 1))
