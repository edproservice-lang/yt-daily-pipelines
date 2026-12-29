#!/usr/bin/env python3
"""Smooth sub-pixel Ken Burns + crossfades + fog/dust overlay (numpy/PIL, parallel), then music mix + burned subs + CTA overlay.
Usage: render.py OUTDIR   (needs images/NN.png, narration.wav, timings.json, episode.json)"""
import json, math, os, re, subprocess, sys, time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
OUT = Path(sys.argv[1]).resolve(); W, H, FPS = 1920, 1080, 30
XF = 1.2; TAIL = 20.0; WORKERS = int(os.environ.get("RENDER_WORKERS", "8"))
R = OUT/"render"; R.mkdir(exist_ok=True)
VIDEO_OUT = Path(os.environ.get("NOVELA_VIDEO_OUT", str(OUT/"video.mp4")))
# Standard 20 s end screen (long-form only): framed placeholders for 2 next-video cards +
# centre Subscribe button, plus a fixed spoken CTA (Sulafat) at the start of the outro.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
from endscreen import make_endscreen  # noqa: E402
ENDSCREEN = np.asarray(make_endscreen("desfecho").resize((W, H)), dtype=np.float32)
OUTRO_VOICE = Path(__file__).resolve().parent / "assets" / "outro_cta_sulafat.wav"
OUTRO_VOICE_DELAY = 0.4  # seconds after the narration ends
END_XF = 0.8  # crossfade from the last story frame into the end screen
MUSIC_DIR = Path("/workspace/ped-grokbot/music")
MUSIC_LIBRARY = Path("/workspace/music-library/desfecho")
MUSIC_FALLBACK = MUSIC_DIR / "good-night.mp3"
sys.path.insert(0, "/workspace/music-library")
from pick import pick_track  # noqa: E402
def log(m): print(time.strftime("%H:%M:%S"), m, flush=True)
tm = json.loads((OUT/"timings.json").read_text()); ep = json.loads((OUT/"episode.json").read_text())
NAR = tm["duration"]; TOTAL = NAR + TAIL; NF = int(round(TOTAL * FPS))
imgs = sorted(p for p in (OUT/"images").glob("[0-9][0-9].png"))
# ---- schedule: images spread over story time; CTA keeps the current image (darkened slightly) ----
cs, ce = tm["cta_start"] - 0.4, tm["cta_end"] + 0.4
story = [x for x in tm["sentences"] if x["kind"] == "story"]
jobs = {Path(j["out"]).name: j for j in json.loads((OUT/"images"/"jobs.json").read_text())}
froms = [jobs.get(p.name, {}).get("from") for p in imgs]
sched = []  # [img_index, start, end] -- each image enters on the narration sentence it illustrates
if all(f is not None for f in froms):
    starts = [0.0] + [story[min(int(f), len(story) - 1)]["start"] - 0.3 for f in froms[1:]]
else:  # no storyboard anchors: spread evenly over story time
    story_len = NAR - (ce - cs); seg = story_len / len(imgs)
    starts = [(i * seg if i * seg < cs else i * seg + (ce - cs)) for i in range(len(imgs))]
for i, a in enumerate(starts):
    sched.append([i, a, starts[i + 1] if i + 1 < len(starts) else TOTAL])
MOVES = [(1.00, 1.09, -0.02, 0.02, 0, 0), (1.09, 1.00, 0.02, -0.02, 0.01, -0.01), (1.04, 1.10, -0.03, 0.03, 0, 0),
         (1.10, 1.03, 0, 0, 0.02, -0.02), (1.02, 1.08, 0.025, -0.025, -0.01, 0.01), (1.08, 1.02, -0.02, 0.02, 0.015, -0.01)]
_cache = {}
def src(i):
    if i not in _cache:
        if len(_cache) > 3: _cache.pop(next(iter(_cache)))
        im = Image.open(imgs[i]).convert("RGB")
        w0, h0 = im.size; m = 0.03  # trim edges (SD sometimes leaves stray pixels on the border)
        im = im.crop((int(w0 * m), int(h0 * m), int(w0 * (1 - m)), int(h0 * (1 - m))))
        im = im.resize((int(W * 1.25), int(H * 1.25)), Image.LANCZOS).filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
        _cache[i] = im
    return _cache[i]
def ease(x): return x * x * (3 - 2 * x)
def kb_frame(i, t):
    _, a, b = sched[i]
    p = min(max((t - a) / max(b - a, 0.1), 0), 1); p = ease(p) * 0.85 + p * 0.15
    z0, z1, x0, x1, y0, y1 = MOVES[i % len(MOVES)]
    if i == len(sched) - 1: z0, z1 = 1.0, 1.06
    z = z0 + (z1 - z0) * p; cx = 0.5 + x0 + (x1 - x0) * p; cy = 0.5 + y0 + (y1 - y0) * p
    S = src(i); sw, sh = S.size
    vw, vh = sw / z, sh / z  # visible window in source pixels (float, sub-pixel)
    left = min(max(cx * sw - vw / 2, 0), sw - vw); top = min(max(cy * sh - vh / 2, 0), sh - vh)
    k = vw / W
    fr = S.transform((W, H), Image.AFFINE, (k, 0, left, 0, k, top), resample=Image.BICUBIC)
    return np.asarray(fr, dtype=np.float32)
# ---- overlay: drifting fog (2 layers) + dust motes ----
rng = np.random.default_rng(7)
def fog_tex(seed, w, h, blur):
    r = np.random.default_rng(seed).random((h, w)).astype(np.float32)
    im = Image.fromarray((r * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))
    a = np.asarray(im, np.float32); a = (a - a.min()) / (a.max() - a.min() + 1e-6)
    return np.clip((a - 0.35) * 1.8, 0, 1)
FW, FH = 960, 540
FOG1 = fog_tex(1, FW * 2, FH, 38); FOG2 = fog_tex(2, FW * 2, FH, 22)
yy = np.linspace(0, 1, FH, dtype=np.float32)[:, None]
MASK = 0.35 + 0.65 * yy ** 1.6  # more fog low in frame, faces stay clear
NP = 70
P = {"x": rng.random(NP) * FW, "y": rng.random(NP) * FH, "vy": -(4 + rng.random(NP) * 10), "vx": rng.random(NP) * 6 - 3,
     "ph": rng.random(NP) * 6.28, "r": 1.2 + rng.random(NP) * 2.2, "a": 0.35 + rng.random(NP) * 0.5}
def overlay(t):
    o1 = int((t * 9) % FW); o2 = int((-t * 15) % FW)
    fog = FOG1[:, o1:o1 + FW] * 0.65 + FOG2[:, o2:o2 + FW] * 0.45
    breathe = 0.85 + 0.15 * math.sin(t * 0.35)
    layer = fog * MASK * 0.16 * breathe
    xs = (P["x"] + P["vx"] * t + 6 * np.sin(t * 0.6 + P["ph"])) % FW
    ys = (P["y"] + P["vy"] * t) % FH
    fl = P["a"] * (0.6 + 0.4 * np.sin(t * 1.3 + P["ph"]))
    for x, y, r, a in zip(xs, ys, P["r"], fl):
        x0, x1 = int(max(x - 3 * r, 0)), int(min(x + 3 * r + 1, FW)); y0, y1 = int(max(y - 3 * r, 0)), int(min(y + 3 * r + 1, FH))
        if x1 <= x0 or y1 <= y0: continue
        gx = np.arange(x0, x1) - x; gy = np.arange(y0, y1)[:, None] - y
        layer[y0:y1, x0:x1] += a * np.exp(-(gx ** 2 + gy ** 2) / (2 * r * r)) * 0.55
    L = np.asarray(Image.fromarray(np.clip(layer * 255, 0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32) / 255
    return L[..., None] * np.array([1.0, 0.95, 0.85], np.float32)  # warm tint
def frame(n):
    t = n / FPS
    act = [i for i, (_, a, b) in enumerate(sched) if a - XF / 2 <= t < b + XF / 2]
    if len(act) >= 2:
        i, j = act[0], act[1]; b = sched[i][2]
        w = ease(min(max((t - (b - XF / 2)) / XF, 0), 1))
        f = kb_frame(i, t) * (1 - w) + kb_frame(j, t) * w
    else:
        f = kb_frame(act[0] if act else len(sched) - 1, t)
    if cs <= t <= ce:  # slight dim during CTA so the card reads well
        d = min(t - cs, ce - t, 0.8) / 0.8; f *= (1 - 0.25 * d)
    if t > NAR:  # 20 s end screen canvas (replaces the old dimmed tail)
        w = ease(min((t - NAR) / END_XF, 1))
        if w < 1:
            d = min((t - NAR) / 3, 1); f = f * (1 - 0.45 * d)
            f = f * (1 - w) + ENDSCREEN * w
        else:
            return ENDSCREEN.astype(np.uint8)
    L = overlay(t) * 255
    f = 255 - (255 - f) * (255 - L) / 255  # screen blend
    return np.clip(f, 0, 255).astype(np.uint8)
def work(args):
    k, n0, n1 = args; dest = R/f"part{k:02d}.mp4"
    if dest.exists() and dest.stat().st_size > 1000 and (R/f"part{k:02d}.ok").exists(): return str(dest)
    p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-threads", "2", "-pix_fmt", "yuv420p", str(dest)], stdin=subprocess.PIPE)
    for n in range(n0, n1): p.stdin.write(frame(n).tobytes())
    p.stdin.close(); p.wait(); (R/f"part{k:02d}.ok").write_text("ok"); return str(dest)
def ass_time(s): return f"{int(s//3600)}:{int(s%3600//60):02d}:{s%60:05.2f}"
def subs():
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,54,&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,3.5,1.5,2,120,120,70,1
Style: CTA,DejaVu Sans,64,&H0000D7FF,&H000000FF,&H00000000,&HAA000000,-1,0,0,0,100,100,1,0,3,18,0,8,140,140,90,1
Style: CTA2,DejaVu Sans,74,&H00FFFFFF,&H000000FF,&H00000000,&HAA000000,-1,0,0,0,100,100,1,0,3,18,0,8,140,140,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for s in tm["sentences"]:
        words = s["text"].split(); chunks, cur = [], []
        for w in words:
            cur.append(w)
            if len(" ".join(cur)) > 70 or (re.search(r"[,;:]$", w) and len(" ".join(cur)) > 35): chunks.append(" ".join(cur)); cur = []
        if cur:
            if chunks and len(" ".join(cur)) < 14: chunks[-1] += " " + " ".join(cur)
            else: chunks.append(" ".join(cur))
        tot = sum(len(c) for c in chunks); t = s["start"]; D = s["end"] - s["start"]
        for c in chunks:
            d = D * len(c) / tot
            # subtitles never run into the end screen
            if t < NAR - END_XF:
                ev.append(f"Dialogue: 0,{ass_time(t)},{ass_time(min(t + d, NAR - END_XF))},Default,,0,0,0,,{c}")
            t += d
    a, b = tm["cta_start"], tm["cta_end"] + 0.6
    ev.append(f"Dialogue: 1,{ass_time(a)},{ass_time(b)},CTA,,0,0,0,,{{\\fad(400,400)}}CURTA  •  COMPARTILHE  •  INSCREVA-SE  •  ATIVE O SININHO")
    ev.append(f"Dialogue: 1,{ass_time(a+1.5)},{ass_time(b)},CTA2,,0,0,0,,{{\\fad(500,400)}}Comente: {tm['cta_word'].upper()}")
    (R/"subs.ass").write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
def music():
    """Loop one LRU library track, loudnorm'd the same as before (I=-20)."""
    dest = R/"music_bed.wav"
    used = R/"music_used.txt"
    track = pick_track(MUSIC_LIBRARY, MUSIC_FALLBACK, record=True)
    log(f"music track {track}")
    if dest.exists() and used.exists() and used.read_text(encoding="utf-8").strip() == str(track):
        return dest
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(track),
         "-af", "aresample=44100,aformat=channel_layouts=stereo,loudnorm=I=-20:TP=-3:LRA=11",
         "-ar", "44100", str(dest)],
        check=True,
    )
    used.write_text(str(track) + "\n", encoding="utf-8")
    return dest
if __name__ == "__main__":
    log(f"render: {len(imgs)} images, narration {NAR:.1f}s + tail {TAIL}s, {NF} frames, workers={WORKERS}")
    step = math.ceil(NF / (WORKERS * 3)); tasks = [(k, n, min(n + step, NF)) for k, n in enumerate(range(0, NF, step))]
    with Pool(WORKERS) as pool:
        parts = []
        for k, pth in enumerate(pool.imap(work, tasks)): parts.append(pth); log(f"part {k+1}/{len(tasks)} done")
    (R/"parts.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    subs(); mb = music()
    # voice -16 LUFS; music bed -20 LUFS * 0.12 (~ -18 dB) under voice; louder in tail, fade out
    outro_ms = int(round((NAR + OUTRO_VOICE_DELAY) * 1000))
    fc = (f"[1:a]aresample=44100,aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=9,apad=whole_dur={TOTAL:.2f}[v];"
          f"[2:a]volume='if(lt(t,{NAR:.2f}),0.16,0.16+0.30*min((t-{NAR:.2f})/3,1))':eval=frame,afade=t=in:d=2,afade=t=out:st={TOTAL-5:.2f}:d=5[m];"
          f"[3:a]aresample=44100,aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=9,adelay={outro_ms}:all=1,apad=whole_dur={TOTAL:.2f}[o];"
          f"[v][m][o]amix=inputs=3:normalize=0:duration=first,alimiter=limit=0.95[a];"
          f"[0:v]subtitles={R/'subs.ass'}:fontsdir=/usr/share/fonts/truetype/dejavu[vv]")
    log("final encode (subs + music)")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(R/"parts.txt"), "-i", str(OUT/"narration.wav"), "-stream_loop", "-1", "-i", str(mb),
                    "-i", str(OUTRO_VOICE), "-filter_complex", fc, "-map", "[vv]", "-map", "[a]", "-t", f"{TOTAL:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                    "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(VIDEO_OUT)], check=True)
    log(f"video ok {VIDEO_OUT} {VIDEO_OUT.stat().st_size/1e6:.1f} MB")
