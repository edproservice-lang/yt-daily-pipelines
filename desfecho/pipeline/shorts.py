#!/usr/bin/env python3
"""Cut 2 vertical YouTube Shorts (9:16, 20-38 s) from a finished episode in TWO versions:
1. YouTube version ({idx:02d}.mp4): CTA for last ~5s: "Vídeo completo no link abaixo ⬇" plus a red downward arrow.
2. TikTok version ({idx:02d}_tiktok.mp4): CTA for last ~5s: "Vídeo completo na bio", no red arrow.

Uses the same images, fixed narration, CC0 music and burned pt-BR subtitles.
Does not upload. On upload, set YouTube's "Related video" / linked video to the full episode.

Usage: shorts.py OUTDIR [--test-one N --test-outdir DIR]
Writes OUTDIR/shorts/01.mp4 and 02.mp4, 01_tiktok.mp4 and 02_tiktok.mp4 and OUTDIR/shorts/shorts_meta.json
Override windows with OUTDIR/shorts_plan.json: [{"start":0.6,"end":46.5,"title":"..."}, ...]
"""
from __future__ import annotations
import argparse, json, math, os, re, shutil, subprocess, sys, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

parser = argparse.ArgumentParser(description="Cut vertical YouTube and TikTok Shorts from an episode.")
parser.add_argument("outdir", help="Episode output directory")
parser.add_argument("--test-one", type=int, help="Test single short index (1-based)")
parser.add_argument("--test-outdir", help="Output directory for test-one")
cli_args = parser.parse_args()

OUT = Path(cli_args.outdir).resolve()
W, H, FPS = 1080, 1920, 30
MIN_DUR = 20.0
MAX_DUR = 38.0
N_SHORTS = 2
WORKERS = int(os.environ.get("SHORTS_WORKERS", "4"))
MUSIC_DIR = Path("/workspace/ped-grokbot/music")
MUSIC_LIBRARY = Path("/workspace/music-library/desfecho")
MUSIC_FALLBACK = MUSIC_DIR / "good-night.mp3"
sys.path.insert(0, "/workspace/music-library")
from pick import pick_track  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from short_titles import choose_short_title  # noqa: E402
SDIR = OUT / "shorts"
if not cli_args.test_one:
    SDIR.mkdir(exist_ok=True)
R = SDIR / "work" if not cli_args.test_one else OUT / "shorts" / "work" # or temp/work
R.mkdir(parents=True, exist_ok=True)

def log(m): print(time.strftime("%H:%M:%S"), m, flush=True)

tm = json.loads((OUT / "timings.json").read_text())
ep = json.loads((OUT / "episode.json").read_text())
NAR = tm["duration"]
story = [s for s in tm["sentences"] if s["kind"] == "story"]
cta_s, cta_e = tm["cta_start"] - 0.4, tm["cta_end"] + 0.4
imgs = sorted(p for p in (OUT / "images").glob("[0-9][0-9].png"))
jobs = {Path(j["out"]).name: j for j in json.loads((OUT / "images" / "jobs.json").read_text())}
froms = [jobs.get(p.name, {}).get("from") for p in imgs]

# Image schedule, same anchors as the full video (sentence "from" in the storyboard).
if all(f is not None for f in froms):
    starts = [0.0] + [story[min(int(f), len(story) - 1)]["start"] - 0.3 for f in froms[1:]]
else:
    seg = NAR / max(len(imgs), 1)
    starts = [i * seg for i in range(len(imgs))]
sched = [[i, a, starts[i + 1] if i + 1 < len(starts) else NAR] for i, a in enumerate(starts)]

HOOK_RE = re.compile(
    r"humilh|demit|derram|café|incompetente|imprestável|não sabia|herdeir|acionista|"
    r"majoritária|arrast|perdão|justa causa|desprezo|deboch|cruel|na frente|"
    r"expuls|cala a boca|cale a boca|cala |congela|herança|testamento|roub|mentir|"
    r"fora|nunca|vergonha|inútil|ridícul|pobre|atreve|ousa|ameaç|gritou|"
    r"recus|imped|assin|document|confess|descob|verdade|dono|dona|"
    r"sai |saia|suma|insulte|xing|riu|debochou|exig|acus",
    re.I,
)
TWIST_RE = re.compile(
    r"verdade|revel|document|testamento|dono|dona|herdeir|assin|confess|descob|"
    r"não sabia|sem saber|abriu|entregou|ficou pálid|empalidec|silêncio|congel",
    re.I,
)

def overlaps_cta(a, b):
    return not (b <= cta_s or a >= cta_e)

def window_for(i0, i1=None):
    """Start on the chosen sentence; end on a sentence boundary when possible."""
    a = story[i0]["start"]
    last = len(story) - 1 if i1 is None else min(i1, len(story) - 1)
    options = []
    for j in range(i0, last + 1):
        b = story[j]["end"]
        if b - a > MAX_DUR:
            break
        if overlaps_cta(a, b):
            break
        if b - a >= MIN_DUR:
            options.append((abs((b - a) - 32), j))
    if not options:
        return None
    _, end_i = min(options)
    b = story[end_i]["end"]
    return {"start": round(a, 3), "end": round(b, 3), "i0": i0, "i1": end_i,
            "text": " ".join(s["text"] for s in story[i0:end_i + 1])}

def _norm(s):
    return re.sub(r"[^\w]+", " ", str(s or "").lower()).strip()

def _free(w, used):
    return w is not None and not any(not (w["end"] <= a or w["start"] >= b) for a, b in used)

def _score(i, second=False):
    s = story[i]
    text = s["text"]
    score = len(HOOK_RE.findall(text)) * 3
    if "!" in text or "?" in text:
        score += 3
    if re.match(r"""^[\s"“—-]*(enquanto isso|em vez disso|e |mas |então |depois|além disso|por isso|assim|nesse momento|naquele momento)""", text, re.I):
        score -= 3
    if re.search(r"^[^.!?]{0,100}\b(amanhecia|amanheceu|cobria|era o templo|cidade|manhã|tarde|noite)\b", text, re.I) and score < 3:
        score -= 3
    # Favor a compact opening line that gets straight to the conflict.
    if len(text.split()) > 30:
        score -= 2
    if second and TWIST_RE.search(text):
        score += 3
    if second:
        score += 2 if s["start"] > NAR * 0.5 else -3
    else:
        score += 1 if s["start"] < NAR * 0.6 else -1
    return score

def auto_hooks():
    specs = ep.get("shorts")
    if not isinstance(specs, list):
        specs = []
    hooks = []
    used = []
    for idx in range(N_SHORTS):
        spec = specs[idx] if idx < len(specs) and isinstance(specs[idx], dict) else {}
        chosen = None
        wanted = _norm(spec.get("hook"))
        generated = False
        if wanted:
            matches = [i for i, s in enumerate(story) if _norm(s["text"]) == wanted]
            if not matches and len(wanted) >= 15:
                matches = [i for i, s in enumerate(story)
                           if wanted in _norm(s["text"]) or
                           (len(_norm(s["text"])) >= 20 and _norm(s["text"]) in wanted)]
            for i in matches:
                # The second Short should follow the first one in the story.
                if hooks and i <= hooks[-1]["i1"]:
                    continue
                w = window_for(i)
                if _free(w, used):
                    chosen = w
                    generated = True
                    break
        if chosen is None:
            candidates = []
            for i, s in enumerate(story):
                w = window_for(i)
                if not _free(w, used):
                    continue
                after = not hooks or s["start"] >= hooks[-1]["end"]
                score = _score(i, second=idx > 0)
                if score <= 0:
                    continue
                # Leave room for a later clip when choosing the first Short.
                if idx == 0 and NAR - w["end"] < 60:
                    continue
                candidates.append((after, score, -i, w))
            if candidates:
                candidates.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
                chosen = candidates[0][3]
        if chosen is None:
            # Fallback for an unusual script: still start at a sentence boundary.
            for allow_cut in (False, True):
                for i, s in enumerate(story):
                    w = window_for(i)
                    if w is None and allow_cut:
                        w = _cut_window(i)
                    if _free(w, used) and (not hooks or w["start"] >= hooks[-1]["end"]):
                        chosen = w
                        break
                if chosen is not None:
                    break
        if chosen is None:
            raise RuntimeError(f"Could not find a 20-38 s window for Short {idx + 1}")
        chosen["title"] = choose_short_title(
            ep, idx + 1, chosen["text"],
            preferred=spec.get("title") if generated else None,
            exclude=[h.get("title") for h in hooks],
        )
        hooks.append(chosen)
        used.append((chosen["start"], chosen["end"]))
    return hooks

def _cut_window(i):
    a = story[i]["start"]
    end = min(a + 35.0, NAR)
    if a < cta_s < end:
        end = cta_s
    if cta_s <= a < cta_e:
        return None
    if end - a < MIN_DUR or overlaps_cta(a, end):
        return None
    return {"start": round(a, 3), "end": round(end, 3), "i0": i, "i1": i,
            "text": " ".join(s["text"] for s in story[i:] if s["start"] < end)}

plan_path = OUT / "shorts_plan.json"
if plan_path.exists():
    plan = json.loads(plan_path.read_text())
    hooks = []
    for p in plan[:N_SHORTS]:
        start_t = float(p["start"])
        end_t = float(p["end"])
        if end_t - start_t > MAX_DUR:
            ends = [x["end"] for x in story if MIN_DUR <= x["end"] - start_t <= MAX_DUR and x["end"] <= end_t]
            end_t = ends[-1] if ends else start_t + MAX_DUR
        if end_t - start_t < MIN_DUR:
            raise ValueError("Short override must be between 20 and 38 seconds")
        text = p.get("text") or " ".join(
            x["text"] for x in story if x["start"] < end_t and x["end"] > start_t
        )
        hooks.append({"start": start_t, "end": end_t,
                      "title": choose_short_title(ep, len(hooks)+1, text, preferred=p.get("title"),
                                                  exclude=[h["title"] for h in hooks]),
                      "text": text})
    log(f"using shorts_plan.json ({len(hooks)} windows)")
else:
    hooks = auto_hooks()
    log(f"auto-picked {len(hooks)} hook windows")
    if len(hooks) < N_SHORTS:
        log(f"warning: only {len(hooks)} windows")

MOVES = [(1.00, 1.08, 0.00, 0.00, -0.02, 0.02), (1.08, 1.00, 0.02, -0.02, 0.02, -0.01),
         (1.02, 1.07, -0.02, 0.02, 0.00, 0.02), (1.07, 1.01, 0.00, 0.00, 0.02, -0.02)]
_cache = {}

def src(i):
    if i not in _cache:
        if len(_cache) > 3:
            _cache.pop(next(iter(_cache)))
        im = Image.open(imgs[i]).convert("RGB")
        w0, h0 = im.size
        m = 0.03
        im = im.crop((int(w0 * m), int(h0 * m), int(w0 * (1 - m)), int(h0 * (1 - m))))
        tw, th = int(W * 1.25), int(H * 1.25)
        sc = max(tw / im.size[0], th / im.size[1])
        nw, nh = int(im.size[0] * sc), int(im.size[1] * sc)
        im = im.resize((nw, nh), Image.LANCZOS).filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
        l, t = (nw - tw) // 2, max(0, (nh - th) // 2 - nh // 12)
        im = im.crop((l, t, l + tw, t + th))
        _cache[i] = im
    return _cache[i]

def ease(x):
    return x * x * (3 - 2 * x)

def kb_frame(i, t):
    _, a, b = sched[i]
    p = min(max((t - a) / max(b - a, 0.1), 0), 1)
    p = ease(p) * 0.85 + p * 0.15
    z0, z1, x0, x1, y0, y1 = MOVES[i % len(MOVES)]
    z = z0 + (z1 - z0) * p
    cx = 0.5 + x0 + (x1 - x0) * p
    cy = 0.42 + y0 + (y1 - y0) * p
    S = src(i); sw, sh = S.size
    vw, vh = sw / z, sh / z
    left = min(max(cx * sw - vw / 2, 0), sw - vw)
    top = min(max(cy * sh - vh / 2, 0), sh - vh)
    k = vw / W
    fr = S.transform((W, H), Image.AFFINE, (k, 0, left, 0, k, top), resample=Image.BICUBIC)
    return np.asarray(fr, dtype=np.float32)

rng = np.random.default_rng(11)
def fog_tex(seed, w, h, blur):
    r = np.random.default_rng(seed).random((h, w)).astype(np.float32)
    im = Image.fromarray((r * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))
    a = np.asarray(im, np.float32); a = (a - a.min()) / (a.max() - a.min() + 1e-6)
    return np.clip((a - 0.35) * 1.8, 0, 1)
FW, FH = 540, 960
FOG1 = fog_tex(3, FW * 2, FH, 28); FOG2 = fog_tex(4, FW * 2, FH, 18)
yy = np.linspace(0, 1, FH, dtype=np.float32)[:, None]
MASK = 0.25 + 0.75 * yy ** 1.8
NP = 50
P = {"x": rng.random(NP) * FW, "y": rng.random(NP) * FH, "vy": -(4 + rng.random(NP) * 10),
     "vx": rng.random(NP) * 6 - 3, "ph": rng.random(NP) * 6.28, "r": 1.2 + rng.random(NP) * 2.2,
     "a": 0.35 + rng.random(NP) * 0.5}

def overlay(t):
    o1 = int((t * 9) % FW); o2 = int((-t * 15) % FW)
    fog = FOG1[:, o1:o1 + FW] * 0.65 + FOG2[:, o2:o2 + FW] * 0.45
    layer = fog * MASK * 0.16 * (0.85 + 0.15 * math.sin(t * 0.35))
    xs = (P["x"] + P["vx"] * t + 6 * np.sin(t * 0.6 + P["ph"])) % FW
    ys = (P["y"] + P["vy"] * t) % FH
    fl = P["a"] * (0.6 + 0.4 * np.sin(t * 1.3 + P["ph"]))
    for x, y, r, a in zip(xs, ys, P["r"], fl):
        x0, x1 = int(max(x - 3 * r, 0)), int(min(x + 3 * r + 1, FW))
        y0, y1 = int(max(y - 3 * r, 0)), int(min(y + 3 * r + 1, FH))
        if x1 <= x0 or y1 <= y0:
            continue
        gx = np.arange(x0, x1) - x; gy = np.arange(y0, y1)[:, None] - y
        layer[y0:y1, x0:x1] += a * np.exp(-(gx ** 2 + gy ** 2) / (2 * r * r)) * 0.55
    L = np.asarray(Image.fromarray(np.clip(layer * 255, 0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32) / 255
    return L[..., None] * np.array([1.0, 0.95, 0.85], np.float32)

XF = 0.8

def frame_at(t):
    act = [i for i, (_, a, b) in enumerate(sched) if a - XF / 2 <= t < b + XF / 2]
    if len(act) >= 2:
        i, j = act[0], act[1]; b = sched[i][2]
        w = ease(min(max((t - (b - XF / 2)) / XF, 0), 1))
        f = kb_frame(i, t) * (1 - w) + kb_frame(j, t) * w
    else:
        f = kb_frame(act[0] if act else len(sched) - 1, t)
    L = overlay(t) * 255
    f = 255 - (255 - f) * (255 - L) / 255
    return np.clip(f, 0, 255).astype(np.uint8)

def ass_time(s):
    return f"{int(s//3600)}:{int(s%3600//60):02d}:{s%60:05.2f}"

def write_subs(h, path: Path):
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,58,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,2,2,50,50,140,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for s in tm["sentences"]:
        if s["end"] <= h["start"] or s["start"] >= h["end"]:
            continue
        a = max(0.0, s["start"] - h["start"])
        b = min(h["end"] - h["start"], s["end"] - h["start"])
        if b - a < 0.15:
            continue
        words = s["text"].split(); chunks, cur = [], []
        for w in words:
            cur.append(w)
            if len(" ".join(cur)) > 28 or (re.search(r"[,;:]$", w) and len(" ".join(cur)) > 16):
                chunks.append(" ".join(cur)); cur = []
        if cur:
            if chunks and len(" ".join(cur)) < 10:
                chunks[-1] += " " + " ".join(cur)
            else:
                chunks.append(" ".join(cur))
        tot = sum(len(c) for c in chunks) or 1
        t = a; D = b - a
        for c in chunks:
            d = D * len(c) / tot
            ev.append(f"Dialogue: 0,{ass_time(t)},{ass_time(min(t+d, b))},Default,,0,0,0,,{c}")
            t += d
    path.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")

def render_visual(h, dest: Path, idx: int):
    dur = h["end"] - h["start"]
    n0 = 0
    n1 = int(round(dur * FPS))
    cache_key = f"{h['start']:.3f}:{h['end']:.3f}"
    if dest.exists() and dest.stat().st_size > 1000 and dest.with_suffix(".ok").exists() and dest.with_suffix(".ok").read_text() == cache_key:
        return dest
    p = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
         "-pix_fmt", "yuv420p", str(dest)],
        stdin=subprocess.PIPE,
    )
    for n in range(n0, n1):
        p.stdin.write(frame_at(h["start"] + n / FPS).tobytes())
    p.stdin.close(); rc = p.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg visual short {idx} failed")
    dest.with_suffix(".ok").write_text(cache_key)
    return dest

def cta_overlay_png(kind: str, dest: Path):
    """Transparent 1080x1920 CTA: compact dark pill + optional red down-arrow, above captions."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 42)
    except Exception:
        font = ImageFont.load_default()
    text = "Vídeo completo no link abaixo ⬇" if kind == "youtube" else "Vídeo completo na bio"
    bbox = font.getbbox(text) if hasattr(font, "getbbox") else draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 36, 16
    pill_w, pill_h = tw + 2 * pad_x, th + 2 * pad_y
    # Captions sit ~y=1700–1780 (ASS MarginV 140). Keep the pill + arrow above that.
    pill_y = 1490
    pill_x = (W - pill_w) // 2
    draw.rounded_rectangle(
        [pill_x, pill_y, pill_x + pill_w, pill_y + pill_h],
        radius=22, fill=(16, 16, 16, 215),
    )
    tx = pill_x + pad_x - bbox[0]
    ty = pill_y + pad_y - bbox[1]
    draw.text((tx, ty), text, font=font, fill=(255, 255, 255, 255),
              stroke_width=3, stroke_fill=(0, 0, 0, 255))
    if kind == "youtube":
        cx = W // 2
        stem_top = pill_y + pill_h + 8
        stem_bot = stem_top + 48
        head_h, head_w, stem_w = 36, 44, 14
        # white outline then red fill, pointing down at the Related-video area
        def arrow(color, o=0):
            draw.rectangle([cx - stem_w // 2 - o, stem_top - o, cx + stem_w // 2 + o, stem_bot + o], fill=color)
            draw.polygon(
                [(cx - head_w // 2 - o, stem_bot), (cx + head_w // 2 + o, stem_bot),
                 (cx, stem_bot + head_h + o)],
                fill=color,
            )
        arrow((255, 255, 255, 255), o=3)
        arrow((229, 57, 53, 255), o=0)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "PNG")
    return dest

def mux(h, vis: Path, idx: int, kind: str = "youtube", out_dir: Path | None = None, music: Path | None = None) -> Path:
    ass = R / f"s{idx:02d}.ass"
    if not ass.exists():
        write_subs(h, ass)
    dur = h["end"] - h["start"]
    cta_png = R / f"cta_{kind}.png"
    cta_overlay_png(kind, cta_png)
    dest_dir = out_dir or SDIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    if kind == "youtube":
        name = f"{idx:02d}_youtube.mp4" if out_dir is not None else f"{idx:02d}.mp4"
    else:
        name = f"{idx:02d}_tiktok.mp4"
    outp = dest_dir / name
    if music is None:
        music = pick_track(MUSIC_LIBRARY, MUSIC_FALLBACK, record=out_dir is None)
    fc = (
        f"[0:v]subtitles={ass}:fontsdir=/usr/share/fonts/truetype/dejavu[vsub];"
        f"[vsub][3:v]overlay=0:0:enable='gte(t,{max(0, dur-5):.3f})':format=auto[vv];"
        f"[1:a]atrim={h['start']:.3f}:{h['end']:.3f},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo,"
        f"loudnorm=I=-16:TP=-1.5:LRA=9[v];"
        f"[2:a]aloop=loop=-1:size=2e9,atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,volume=0.16,"
        f"afade=t=in:d=0.4,afade=t=out:st={max(dur-0.8,0):.2f}:d=0.8[m];"
        f"[v][m]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.95[a]"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(vis), "-i", str(OUT / "narration.wav"),
         "-stream_loop", "-1", "-i", str(music), "-i", str(cta_png), "-filter_complex", fc, "-map", "[vv]", "-map", "[a]",
         "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
         "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(outp)],
        check=True,
    )
    return outp

def work(item):
    idx, h = item
    vis = R / f"v{idx:02d}.mp4"
    log(f"short {idx} visual {h['start']:.1f}-{h['end']:.1f}s ({h['end']-h['start']:.1f}s)")
    render_visual(h, vis, idx)
    return idx, h, vis

if __name__ == "__main__":
    if cli_args.test_one is not None:
        if not cli_args.test_outdir:
            print("Error: --test-outdir is required with --test-one", file=sys.stderr)
            sys.exit(1)
        test_idx = cli_args.test_one
        test_out = Path(cli_args.test_outdir).resolve()
        test_out.mkdir(parents=True, exist_ok=True)
        if not (1 <= test_idx <= len(hooks)):
            print(f"Error: test-one index {test_idx} out of range (1-{len(hooks)})", file=sys.stderr)
            sys.exit(1)
        h = hooks[test_idx - 1]
        vis = R / f"v{test_idx:02d}.mp4"
        if not (vis.exists() and vis.stat().st_size > 1000):
            log(f"Rendering visual for test short {test_idx}")
            render_visual(h, vis, test_idx)
        else:
            log(f"Reusing existing visual for test short {test_idx}")
        # Same track on both versions; do not write used.log or OUTDIR/shorts/*.mp4
        music = pick_track(MUSIC_LIBRARY, MUSIC_FALLBACK, record=False)
        log(f"test music (not logged): {music.name}")
        yt_out = mux(h, vis, test_idx, "youtube", out_dir=test_out, music=music)
        tt_out = mux(h, vis, test_idx, "tiktok", out_dir=test_out, music=music)
        log(f"Test mux complete for short {test_idx}: {yt_out}  {tt_out}")
        sys.exit(0)

    log(f"{len(hooks)} shorts, workers={WORKERS}")
    items = list(enumerate(hooks, 1))
    visuals = []
    with Pool(min(WORKERS, len(items))) as pool:
        for idx, h, vis in pool.imap(work, items):
            visuals.append((idx, h, vis))
            log(f"short {idx} visual done")
    meta_shorts = []
    for idx, h, vis in visuals:
        music = pick_track(MUSIC_LIBRARY, MUSIC_FALLBACK, record=True)
        log(f"short {idx} music {music.name}")
        outp_yt = mux(h, vis, idx, "youtube", music=music)
        outp_tt = mux(h, vis, idx, "tiktok", music=music)
        title = choose_short_title(ep, idx, h.get("text", ""), preferred=h.get("title"))
        dur = h["end"] - h["start"]
        desc = (
            f"{title}\n\nEsta história é uma obra de ficção.\n"
            f"Assista a história completa no canal O Desfecho Inesperado.\n\n"
            f"#shorts #odesfechoinesperado #história #justiça"
        )
        meta_shorts.append({
            "file": str(outp_yt),
            "tiktok_file": str(outp_tt),
            "title": title,
            "description": desc,
            "start_seconds": round(h["start"], 3),
            "end_seconds": round(h["end"], 3),
            "duration_seconds": round(dur, 2),
            "related_video": "Set YouTube Related video / linked full video to the full episode when uploading.",
        })
        log(f"short {idx} mux ok (yt+tt) {outp_yt.stat().st_size/1e6:.1f} MB  {title}")
    meta = {
        "episode_title": ep["title"],
        "channel": "O Desfecho Inesperado",
        "n": len(meta_shorts),
        "note": "Do not upload from this script. When uploading, set YouTube's Related video to the full episode.",
        "shorts": meta_shorts,
    }
    (SDIR / "shorts_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"wrote {SDIR}/shorts_meta.json")
