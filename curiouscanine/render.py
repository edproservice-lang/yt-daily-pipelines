import json, subprocess, os, glob, sys, math
from concurrent.futures import ThreadPoolExecutor

from media import (
    MAX_IMAGE_SEC, image_count, append_manifest_to_used,
)

j = json.load(open("script.json"))
C = json.load(open("chunks.json"))
T = json.load(open("timings.json"))
texts, secof = C["texts"], C["secof"]
N = len(texts)
dur = [
    float(
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f"audio/c{i:02d}.mp3"],
            capture_output=True, text=True,
        ).stdout
    )
    for i in range(N)
]
GAP = 0.35
MUSIC_FALLBACK = "/workspace/curiouscanine/music/sincere-love-ukulele.mp3"  # Monplaisir, CC0 (FreePD)
MUSIC_LIBRARY = "/workspace/music-library/curiouscanine"
sys.path.insert(0, "/workspace/music-library")
from pick import pick_track  # noqa: E402
FONT = "DejaVu Sans"
WORD = os.environ.get("CC_WORD", "KISSES").upper()
WORD_TIMES = []
# Standard 20 s end screen appended to the LONG video only (Shorts unchanged):
# framed placeholders for 2 next-video cards + centre Subscribe button, plus a fixed
# spoken CTA (edge-tts en-US-AvaNeural, same voice as the narration) at its start.
OUTRO_SECONDS = 20.0
OUTRO_XF = 0.8
OUTRO_VOICE_DELAY = 0.4
OUTRO_VOICE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "outro_cta_ava.wav")
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
PARTICLE_VERSION = 2
PARTICLE_FPS = 24
PARTICLE_SECONDS = 10
# z0, z1, x-pan, y-pan (pan as a fraction of frame; stay above zoom 1.05 so there is room)
MOVES = [
    (1.05, 1.16,  0.04,  0.00),
    (1.16, 1.05, -0.04,  0.02),
    (1.06, 1.14, -0.03, -0.02),
    (1.15, 1.05,  0.00,  0.04),
    (1.05, 1.14,  0.03, -0.03),
    (1.14, 1.05, -0.02,  0.03),
]


def ken_burns_vf(W, H, fr, n, short=False):
    """2x pre-scale + zoom/pan. Alternating directions, clamped, no 1.0 start (avoids jitter/shake)."""
    z0, z1, px, py = MOVES[n % len(MOVES)]
    span = max(fr - 1, 1)
    if short:
        pre = f"scale=-2:{H * 2},crop={W * 2}:{H * 2}"
    else:
        pre = f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2}"
    zexpr = f"{z0}+({z1}-{z0})*on/{span}"
    xexpr = f"min(iw-iw/zoom,max(0,(iw-iw/zoom)/2+({px})*iw*(on/{span}-0.5)))"
    yexpr = f"min(ih-ih/zoom,max(0,(ih-ih/zoom)/2+({py})*ih*(on/{span}-0.5)))"
    return f"{pre},zoompan=z='{zexpr}':x='{xexpr}':y='{yexpr}':d={fr}:s={W}x{H}:fps=24"


def ensure_particles(w, h, fps=None, seconds=None):
    """Looping gold-white dust/bokeh at Desfecho intensity, with clearly visible drift.

    Fog opacity, mote count, size and brightness match Desfecho. Travel is faster
    so flakes rise/float diagonally across a good part of the frame in a few
    seconds (Desfecho's pixel speeds looked frozen against Ken Burns).
    """
    fps = PARTICLE_FPS if fps is None else fps
    seconds = PARTICLE_SECONDS if seconds is None else seconds
    os.makedirs(ASSETS_DIR, exist_ok=True)
    dest = os.path.join(ASSETS_DIR, f"particles_v{PARTICLE_VERSION}_{w}x{h}.mp4")
    if os.path.isfile(dest) and os.path.getsize(dest) > 1000:
        return dest
    import numpy as np
    from PIL import Image, ImageFilter

    tmp = dest + ".tmp.mp4"
    fw, fh = w // 2, h // 2
    rng = np.random.default_rng(11)

    def fog_tex(seed, tw, th, blur):
        r = np.random.default_rng(seed).random((th, tw)).astype(np.float32)
        im = Image.fromarray((r * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))
        a = np.asarray(im, np.float32)
        a = (a - a.min()) / (a.max() - a.min() + 1e-6)
        return np.clip((a - 0.35) * 1.8, 0, 1)

    fog1 = fog_tex(3, fw * 2, fh, 38)
    fog2 = fog_tex(5, fw * 2, fh, 22)
    yy = np.linspace(0, 1, fh, dtype=np.float32)[:, None]
    mask = 0.35 + 0.65 * (yy ** 1.6)  # same falloff as Desfecho (more fog low in frame)
    NP = 70  # Desfecho mote count
    # Speeds are in half-res pixels/s. ~3–6s to cross a good part of the frame.
    P = {
        "x": rng.random(NP) * fw,
        "y": rng.random(NP) * fh,
        "vy": -(36 + rng.random(NP) * 40),
        "vx": (10 + rng.random(NP) * 18) * rng.choice(np.array([-1.0, 1.0]), NP),
        "ph": rng.random(NP) * 6.28,
        "r": 1.2 + rng.random(NP) * 2.2,  # Desfecho size
        "a": 0.35 + rng.random(NP) * 0.5,  # Desfecho brightness
    }
    tint = np.array([1.0, 0.98, 0.90], np.float32)  # keep light gold-white
    nf = int(round(seconds * fps))
    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
            "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", tmp,
        ],
        stdin=subprocess.PIPE,
    )
    for i in range(nf):
        t = i / fps
        o1 = int((t * 48) % fw)
        o2 = int((-t * 72) % fw)
        fog = fog1[:, o1:o1 + fw] * 0.65 + fog2[:, o2:o2 + fw] * 0.45
        breathe = 0.85 + 0.15 * math.sin(t * 0.35)
        layer = fog * mask * 0.16 * breathe  # Desfecho fog opacity
        xs = (P["x"] + P["vx"] * t + 18 * np.sin(t * 0.9 + P["ph"])) % fw
        ys = (P["y"] + P["vy"] * t) % fh
        fl = P["a"] * (0.6 + 0.4 * np.sin(t * 1.3 + P["ph"]))
        for x, y, r, a in zip(xs, ys, P["r"], fl):
            x0, x1 = int(max(x - 3 * r, 0)), int(min(x + 3 * r + 1, fw))
            y0, y1 = int(max(y - 3 * r, 0)), int(min(y + 3 * r + 1, fh))
            if x1 <= x0 or y1 <= y0:
                continue
            gx = np.arange(x0, x1) - x
            gy = np.arange(y0, y1)[:, None] - y
            layer[y0:y1, x0:x1] += a * np.exp(-(gx ** 2 + gy ** 2) / (2 * r * r)) * 0.55
        L = np.asarray(
            Image.fromarray(np.clip(layer * 255, 0, 255).astype(np.uint8)).resize((w, h), Image.BILINEAR),
            np.float32,
        ) / 255
        frame = np.clip(L[..., None] * tint * 255, 0, 255).astype(np.uint8)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) < 1000:
        raise SystemExit(f"particle overlay encode failed rc={rc}")
    os.replace(tmp, dest)
    return dest



def _particle_blend_vfilter(ov_input=3, with_subs=None):
    """Loop the cached overlay and screen-blend it; reset PTS so it keeps moving on long videos."""
    n = int(round(PARTICLE_SECONDS * PARTICLE_FPS))
    vf = (
        f"[0:v]setpts=PTS-STARTPTS,format=gbrp[bv];"
        f"[{ov_input}:v]loop=-1:size={n}:start=0,setpts=N/{PARTICLE_FPS}/TB,format=gbrp[ov];"
        f"[bv][ov]blend=all_mode=screen:shortest=1,format=yuv420p"
    )
    if with_subs:
        vf += f",subtitles={with_subs}[v]"
    else:
        vf += "[v]"
    return vf


def sh(c):
    subprocess.run(c, shell=True, check=True, stderr=subprocess.DEVNULL)


def ts(t):
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def section_windows(idxs, total):
    starts = []
    t = 0
    for i in idxs:
        starts.append(t)
        t += dur[i] + GAP
    secs = []
    for k, i in enumerate(idxs):
        if not secs or secs[-1][0] != secof[i]:
            secs.append([secof[i], starts[k], starts[k] + dur[i] + GAP])
        else:
            secs[-1][2] = starts[k] + dur[i] + GAP
    if secs:
        secs[-1][2] = total
    return starts, secs


def plan_segments(secs, img_dir="img", virtual=False):
    """Split each section across enough stills so no image is held > 5.0s.

    If virtual=True, plan durations even when files are missing (dry-run).
    """
    segs = []
    report = []
    for sid, a, b in secs:
        length = b - a
        imgs = sorted(glob.glob(os.path.join(img_dir, f"s{sid:02d}_*.jpg")))
        need = image_count(length)
        if virtual:
            n = need
            if len(imgs) < n:
                imgs = imgs + [f"{img_dir}/s{sid:02d}_{m}.jpg" for m in range(n)]
            imgs = imgs[:n]
        else:
            n = image_count(length, available=len(imgs) if imgs else 0)
            if n is None:
                raise SystemExit(
                    f"section {sid} needs {need} images for {length:.2f}s, has {len(imgs)}"
                )
            imgs = imgs[:n]
        per = length / len(imgs)
        if per > MAX_IMAGE_SEC + 1e-6:
            raise SystemExit(f"section {sid} would hold a still for {per:.3f}s (max {MAX_IMAGE_SEC})")
        for im in imgs:
            segs.append((im, per))
        report.append((sid, length, len(imgs), per))
    return segs, report


def build(idxs, W, H, out, short=False, endcard=None, dry_run=False, img_dir="img", label=None):
    os.makedirs("work", exist_ok=True)
    tag = os.path.basename(out)[:-4]
    wd = f"work/{tag}"
    os.makedirs(wd, exist_ok=True)
    starts = []
    t = 0
    for i in idxs:
        starts.append(t)
        t += dur[i] + GAP
    total = t
    if endcard:
        total += 3.0
    _, secs = section_windows(idxs, total)
    # recompute with endcard already in total; section_windows uses the same starts
    segs, report = plan_segments(secs, img_dir=img_dir, virtual=dry_run)
    if dry_run:
        return total, segs, report

    # audio
    lst = open(f"{wd}/a.txt", "w")
    sh(f"ffmpeg -y -v error -f lavfi -i anullsrc=r=24000:cl=mono -t {GAP} {wd}/gap.wav")
    for i in idxs:
        sh(f"ffmpeg -y -v error -i audio/c{i:02d}.mp3 -ar 24000 -ac 1 {wd}/c{i}.wav")
        lst.write(f"file 'c{i}.wav'\nfile 'gap.wav'\n")
    lst.close()
    sh(f"ffmpeg -y -v error -f concat -safe 0 -i {wd}/a.txt -c copy {wd}/nar.wav")

    # subs
    ass = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,Outline,Shadow,Alignment,MarginL,MarginR,MarginV",
        f"Style: D,{FONT},{74 if short else 54},&H00FFFFFF,&H00000000,&H80000000,1,4,1,2,{80 if short else 120},{80 if short else 120},{int(H*0.2) if short else 70}",
        f"Style: W,{FONT},{150 if not short else 170},&H0000E5FF,&H00000000,&HA0000000,1,9,3,8,60,60,{140 if not short else 380}",
        f"Style: L,{FONT},44,&H00FFFFFF,&H00000000,&H90000000,1,3,1,8,40,40,150",
        "[Events]", "Format: Layer,Start,End,Style,Text",
    ]
    if label:
        ass.append(f"Dialogue: 1,{ts(0)},{ts(total)},L,{label}")
    for k, i in enumerate(idxs):
        tw = texts[i].replace("’", "'").split()
        L = [len(x) + 2 for x in tw]
        tot = sum(L)
        acc = 0
        ws = []
        a0 = 0.05
        span = dur[i] - 0.2
        for x, l in zip(tw, L):
            ws.append((x + " ", a0 + span * acc / tot, a0 + span * (acc + l) / tot))
            acc += l
        n = 5 if short else 8
        g = [ws[a:a + n] for a in range(0, len(ws), n)]
        for q, grp in enumerate(g):
            a = starts[k] + grp[0][1]
            b = starts[k] + (g[q + 1][0][1] if q + 1 < len(g) else grp[-1][2] + 0.2)
            b = max(b, a + 0.3)
            ass.append(f"Dialogue: 0,{ts(a)},{ts(b)},D,{''.join(w[0] for w in grp).strip()}")
    if endcard:
        ass.append(f"Dialogue: 0,{ts(total-3)},{ts(total)},D,{endcard}")
    if not short and not endcard:
        # long video: no story subtitle may linger into the end screen
        fixed = []
        for line in ass:
            parts = line.split(",", 9)
            if line.startswith("Dialogue: 0,") and len(parts) == 10:
                hh, mm, ss = parts[2].split(":")
                end_s = int(hh) * 3600 + int(mm) * 60 + float(ss)
                if end_s > total - OUTRO_XF:
                    parts[2] = ts(total - OUTRO_XF)
                    line = ",".join(parts)
            fixed.append(line)
        ass = fixed
    # comment-word overlay: big text when WORD is spoken (whisper word timings)
    for k, i in enumerate(idxs):
        if WORD in texts[i]:
            t0 = None
            for seg in T.get(str(i), []):
                for w, a, b in seg["w"]:
                    if WORD.lower() in w.lower():
                        t0 = a
            if t0 is None:
                pos = texts[i].index(WORD) / len(texts[i])
                t0 = dur[i] * pos
            a = starts[k] + max(0, t0 - 0.3)
            b = min(total - (0 if short else OUTRO_XF), a + 4.0)
            ass.append(f"Dialogue: 2,{ts(a)},{ts(b)},W,{{\\fad(150,200)}}Comment: {WORD}")
            WORD_TIMES.append((out, round(a, 2), round(b, 2)))
    open(f"{wd}/s.ass", "w").write("\n".join(ass))

    jobs = []
    for n, (im, d) in enumerate(segs):
        # Cap frames so a rounding bump cannot exceed 5.00s.
        d = min(d, MAX_IMAGE_SEC)
        fr = int(round(d * 24)) + 2
        max_frames = int(MAX_IMAGE_SEC * 24)
        out_frames = min(fr - 2, max_frames)
        vf = ken_burns_vf(W, H, fr, n, short=short)
        jobs.append(
            f'ffmpeg -y -v error -i {im} -vf "{vf},format=yuv420p" -frames:v {out_frames} -c:v libx264 -preset veryfast -crf 23 {wd}/v{n:03d}.mp4'
        )
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(sh, jobs))
    open(f"{wd}/v.txt", "w").write("".join(f"file 'v{n:03d}.mp4'\n" for n in range(len(segs))))
    sh(f"ffmpeg -y -v error -f concat -safe 0 -i {wd}/v.txt -c copy {wd}/v.mp4")
    # CC_MUSIC lets the Shorts reuse the long video's track (picked once per day)
    from pathlib import Path as _P
    music = _P(os.environ["CC_MUSIC"]) if os.environ.get("CC_MUSIC") else pick_track(MUSIC_LIBRARY, MUSIC_FALLBACK, record=True)
    print(f"music: {music} (mix -23dB, same as before)")
    try:
        open("music_used.txt", "a", encoding="utf-8").write(f"{out}\t{music.name}\n")
    except Exception:
        pass
    particles = ensure_particles(W, H)
    # long video: keep the music going into the 20 s end screen (fade happens at the very end)
    story_fade = "" if not (short or endcard) else f",afade=t=out:st={total-3}:d=3"
    fc = (
        f"[1:a]apad[n];[2:a]volume=-23dB,afade=t=in:st=0:d=2[m];"
        f"[n][m]amix=inputs=2:duration=first:normalize=0{story_fade}[a];"
        + _particle_blend_vfilter(3, with_subs=f"{wd}/s.ass")
    )
    if short or endcard:
        sh(
            f"""ffmpeg -y -v error -i {wd}/v.mp4 -i {wd}/nar.wav -stream_loop -1 -i '{music}' -i '{particles}' -filter_complex "{fc}" -map "[v]" -map "[a]" -t {total} -c:v libx264 -preset veryfast -crf 23 -c:a aac -b:a 160k -movflags +faststart {out}"""
        )
        return total, segs, report

    # ---- long video: story, then the standard 20 s end screen ----
    story_total = total
    final_total = story_total + OUTRO_SECONDS
    story_mp4 = f"{wd}/story.mp4"
    sh(
        f"""ffmpeg -y -v error -i {wd}/v.mp4 -i {wd}/nar.wav -stream_loop -1 -i '{music}' -i '{particles}' -filter_complex "{fc}" -map "[v]" -map "[a]" -t {story_total} -c:v libx264 -preset veryfast -crf 23 -c:a aac -b:a 160k -ar 24000 -ac 1 {story_mp4}"""
    )
    sys.path.insert(0, os.path.join(REPO_ROOT, "common"))
    from endscreen import make_endscreen
    es_png = f"{wd}/endscreen.png"
    make_endscreen("curiouscanine").resize((W, H)).save(es_png)
    outro_ms = int(round((story_total + OUTRO_VOICE_DELAY) * 1000))
    # music stays at the story level (-23 dB) through the outro and fades over the last 4.5 s
    fc2 = (
        f"[0:v]fps=24,scale={W}:{H},setsar=1,format=yuv420p[es];"
        f"[1:v]fps=24,scale={W}:{H},setsar=1,format=yuv420p[st];"
        f"[st][es]xfade=transition=fade:duration={OUTRO_XF}:offset={max(story_total - OUTRO_XF, 0):.3f},fps=24[v];"
        f"[1:a]aresample=24000,aformat=channel_layouts=mono,apad=whole_dur={final_total:.3f}[sa];"
        # continue the same music bed (same level as in the story) under the end screen
        f"[3:a]aresample=24000,aformat=channel_layouts=mono,volume=-23dB,atrim=0:{OUTRO_SECONDS + 1:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=in:d=0.6,adelay={int(round(story_total * 1000))}:all=1,apad=whole_dur={final_total:.3f}[om];"
        f"[2:a]aresample=24000,aformat=channel_layouts=mono,adelay={outro_ms}:all=1,apad=whole_dur={final_total:.3f}[ov];"
        f"[sa][ov][om]amix=inputs=3:normalize=0:duration=longest,afade=t=out:st={final_total - 4.5:.3f}:d=4.5,atrim=0:{final_total:.3f}[a]"
    )
    sh(
        f"""ffmpeg -y -v error -loop 1 -framerate 24 -t {OUTRO_SECONDS + OUTRO_XF} -i '{es_png}' -i {story_mp4} -i '{OUTRO_VOICE}' -stream_loop -1 -i '{music}' -filter_complex "{fc2}" -map "[v]" -map "[a]" -t {final_total:.3f} -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p -r 24 -c:a aac -b:a 160k -ar 24000 -ac 1 -movflags +faststart {out}"""
    )
    print(f"end screen: story {story_total:.2f}s + outro {OUTRO_SECONDS:.0f}s = {final_total:.2f}s")
    return final_total, segs, report


def _print_report(label, total, report):
    holds = [per for _, _, _, per in report]
    print(
        f"{label}: {total:.2f}s ({total/60:.2f} min), {len(report)} sections, "
        f"{sum(n for _,_,n,_ in report)} stills, "
        f"hold {min(holds):.2f}–{max(holds):.2f}s"
    )
    for sid, length, n, per in report:
        flag = " OVER" if per > MAX_IMAGE_SEC + 1e-6 else ""
        print(f"  s{sid:02d} {length:.2f}s -> {n} imgs x {per:.2f}s{flag}")
    if holds and max(holds) <= MAX_IMAGE_SEC + 1e-6:
        print(f"PASS: all stills <= {MAX_IMAGE_SEC:.1f}s")
        return True
    print(f"FAIL: a still exceeds {MAX_IMAGE_SEC:.1f}s")
    return False


def test_cap(sample=False):
    ok = True
    # Synthetic cases, no ffmpeg.
    cases = [
        (4.0, 1, 4.0),
        (5.0, 1, 5.0),
        (5.01, 2, 2.505),
        (6.0, 2, 3.0),
        (10.0, 2, 5.0),
        (10.2, 3, 3.4),
        (20.0, 5, 4.0),  # target ~4.25s prefers 5 over 4x5.0
        (30.67, 7, 30.67 / 7),
        (38.91, 9, 38.91 / 9),
        (21.84, 5, 21.84 / 5),
    ]
    for length, expect_n, expect_per in cases:
        n = image_count(length)
        per = length / n
        if n != expect_n or per > MAX_IMAGE_SEC + 1e-6:
            print(f"FAIL case {length}: n={n} expected {expect_n}, per={per:.3f}")
            ok = False
        else:
            print(f"ok  {length:.2f}s -> {n} x {per:.2f}s")

    # Plan the existing long video and each Short against current timings.
    # Use virtual files so we can report the needed split even though video 1
    # only stored 4 photos per section.
    total = sum(dur) + GAP * N
    _, secs = section_windows(list(range(N)), total)
    segs, report = plan_segments(secs, virtual=True)
    ok = _print_report("long (virtual plan)", total, report) and ok
    if any(per > MAX_IMAGE_SEC + 1e-6 for *_, per in report):
        ok = False

    plan = json.load(open("shorts_plan.json"))
    for k, p in enumerate(plan):
        idxs = p["chunks"]
        t = sum(dur[i] + GAP for i in idxs) + 3.0
        _, secs = section_windows(idxs, t)
        _, sreport = plan_segments(secs, virtual=True)
        ok = _print_report(f"short{k+1} (virtual plan)", t, sreport) and ok

    if not sample:
        return ok

    # Cheap sample: first ~12s of audio (chunks 0) would be one long still
    # under the old 4-per-section rule; under the cap it must become 3 stills.
    # Encode only the stills (no music/TTS mix) from three existing photos.
    sample_dir = "work/captest"
    os.makedirs(sample_dir, exist_ok=True)
    length = 12.0
    n = image_count(length)
    imgs = sorted(glob.glob("img/s00_*.jpg"))[:n]
    if len(imgs) < n:
        print("SKIP sample encode: not enough s00 photos")
        return ok
    per = length / n
    print(f"sample encode: {n} stills x {per:.2f}s")
    jobs = []
    for i, im in enumerate(imgs):
        d = min(per, MAX_IMAGE_SEC)
        fr = int(round(d * 24)) + 2
        out_frames = min(fr - 2, int(MAX_IMAGE_SEC * 24))
        vf = f"scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,zoompan=z='min(1+0.0004*on,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={fr}:s=1280x720:fps=24"
        jobs.append(
            f'ffmpeg -y -v error -i {im} -vf "{vf},format=yuv420p" -frames:v {out_frames} -c:v libx264 -preset veryfast -crf 23 {sample_dir}/v{i:03d}.mp4'
        )
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(sh, jobs))
    holds = []
    for i in range(n):
        pth = f"{sample_dir}/v{i:03d}.mp4"
        d = float(
            subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", pth],
                capture_output=True, text=True,
            ).stdout
        )
        holds.append(d)
        print(f"  sample clip {i}: {d:.3f}s")
        if d > MAX_IMAGE_SEC + 0.06:
            print(f"FAIL sample clip {i} is {d:.3f}s")
            ok = False
    print("sample holds:", holds)
    return ok



def _test_motion():
    """~9s clip (2 stills) + 1 frame, no music-log write, no used-images append, no upload."""
    out_dir = "/workspace/curiouscanine/test-motion"
    os.makedirs(out_dir, exist_ok=True)
    wd = os.path.join(out_dir, "work")
    os.makedirs(wd, exist_ok=True)
    imgs = sorted(glob.glob("img/s00_*.jpg"))[:2]
    if len(imgs) < 2:
        imgs = sorted(glob.glob("img/*.jpg"))[:2]
    if len(imgs) < 2:
        raise SystemExit("test-motion needs 2 stills in img/")
    W, H = 1920, 1080
    per = 4.5
    jobs = []
    for n, im in enumerate(imgs):
        d = min(per, MAX_IMAGE_SEC)
        fr = int(round(d * 24)) + 2
        out_frames = min(fr - 2, int(MAX_IMAGE_SEC * 24))
        vf = ken_burns_vf(W, H, fr, n, short=False)
        jobs.append(
            f'ffmpeg -y -v error -i {im} -vf "{vf},format=yuv420p" -frames:v {out_frames} -c:v libx264 -preset veryfast -crf 23 {wd}/v{n:03d}.mp4'
        )
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(sh, jobs))
    open(f"{wd}/v.txt", "w").write("".join(f"file 'v{n:03d}.mp4'\n" for n in range(len(imgs))))
    sh(f"ffmpeg -y -v error -f concat -safe 0 -i {wd}/v.txt -c copy {wd}/v.mp4")
    dur_s = float(
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f"{wd}/v.mp4"],
            capture_output=True, text=True,
        ).stdout
    )
    total = min(dur_s, 10.0)
    if os.path.isfile("work/long/nar.wav"):
        nar = "work/long/nar.wav"
    elif os.path.isfile("audio/c00.mp3"):
        nar = "audio/c00.mp3"
    else:
        sh(f"ffmpeg -y -v error -f lavfi -i anullsrc=r=24000:cl=mono -t {total} {wd}/silence.wav")
        nar = f"{wd}/silence.wav"
    music = pick_track(MUSIC_LIBRARY, MUSIC_FALLBACK, record=False)
    particles = ensure_particles(W, H)
    out = os.path.join(out_dir, "test2.mp4")
    frame = os.path.join(out_dir, "frame2.jpg")
    fc = (
        f"[1:a]apad[n];[2:a]volume=-23dB,afade=t=in:st=0:d=1[m];"
        f"[n][m]amix=inputs=2:duration=first:normalize=0,afade=t=out:st={max(total-1, 0):.2f}:d=1[a];"
        + _particle_blend_vfilter(3)
    )
    sh(
        f"""ffmpeg -y -v error -i {wd}/v.mp4 -i {nar} -stream_loop -1 -i '{music}' -i '{particles}' -filter_complex "{fc}" -map "[v]" -map "[a]" -t {total:.3f} -c:v libx264 -preset veryfast -crf 23 -c:a aac -b:a 160k -movflags +faststart {out}"""
    )
    sh(f"ffmpeg -y -v error -ss 4 -i {out} -frames:v 1 -q:v 3 {frame}")
    print(f"test-motion video: {out} ({total:.2f}s)")
    print(f"test-motion frame: {frame}")
    print(f"particles: {particles}")
    print(f"music (not recorded): {music}")


if __name__ == "__main__":
    args = sys.argv[1:]
    dry = "--dry-run" in args
    sample = "--sample" in args
    args = [a for a in args if not a.startswith("--")]
    which = args[0] if args else "long"

    if which == "test-cap":
        ok = test_cap(sample=sample)
        raise SystemExit(0 if ok else 1)

    if which == "test-motion":
        _test_motion()
        raise SystemExit(0)

    if which == "long":
        total, segs, report = build(list(range(N)), 1920, 1080, "long.mp4", dry_run=dry)
        _print_report("long", total, report)
        if not dry:
            print(total)
            print("WORD overlays:", WORD_TIMES)
            n = append_manifest_to_used()
            print(f"used_images.txt: appended {n} new ids")
    else:
        plan = json.load(open("shorts_plan.json"))
        for k, p in enumerate(plan):
            total, segs, report = build(
                p["chunks"], 1080, 1920, f"short{k+1}.mp4", True, p["endcard"], dry_run=dry, label=p.get("label")
            )
            _print_report(f"short{k+1}", total, report)
            if not dry:
                print(k, total)
        if not dry:
            n = append_manifest_to_used()
            print(f"used_images.txt: appended {n} new ids")
