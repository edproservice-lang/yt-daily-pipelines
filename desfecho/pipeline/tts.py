#!/usr/bin/env python3
"""Narration: Gemini TTS (TV Receitas key) chunked, CTA spliced after ~60 s,
sentence timings via silence alignment. Fallback: edge-tts pt-BR-ThalitaMultilingualNeural.

PERMANENT RULE — style/voice instructions must NEVER be narrated.
  * The spoken `text` field is a verbatim transcript only (the story or the CTA).
  * Delivery style goes in speechMetadata.style (Gemini 3.8 TTS), never in the text.
  * systemInstruction is not supported by Gemini TTS and must not be used as a workaround.
  * Every chunk is transcribed (first ~15 s) before use. If instruction words are heard,
    the leaked preamble is trimmed by timestamp; only if trim fails do we regenerate
    (respect the daily free-tier cap). A chunk that still fails the check is rejected.

Usage: tts.py OUTDIR  -> narration.wav, timings.json
Env: NOVELA_VOICE, NOVELA_TTS_MODELS, NOVELA_CHUNK_WORDS, NOVELA_TTS=edge, NOVELA_NO_REGEN=1
"""
import base64, json, re, subprocess, sys, time, urllib.request, urllib.error, wave, os, shutil
from pathlib import Path

out = Path(sys.argv[1]); ep = json.loads((out/"episode.json").read_text())
W = out/"tts"; W.mkdir(exist_ok=True)
KEY = Path("/home/box/.secrets/gemini_clave_vision_key_alt").read_text().strip()
# free tier: ~10 requests/day per TTS model -> keep chunks big (≈6 requests per episode)
MODELS = os.environ.get("NOVELA_TTS_MODELS", "gemini-3.8-flash-tts,gemini-3.1-flash-tts-preview,gemini-2.5-flash-preview-tts").split(",")
VOICE = os.environ.get("NOVELA_VOICE", "Sulafat")
# Style is NEVER concatenated into the spoken text. It travels only in speechMetadata.style.
# Keep this short: long "director notes" are more likely to be spoken if a model ignores the field.
STYLE_META = "warm dramatic Brazilian Portuguese novela narrator, natural calm pace, subtle emotion, natural pauses"
RATE = 24000
CHECK_PY = Path(__file__).resolve().parent / "tts_check.py"
SDENV = Path("/workspace/youtube-novelinha/sdenv/venv/bin/python")
INSTR_RE = re.compile(
    r"\b(leia em portugu[eê]s|leia exatamente o texto|sem acrescentar nada|"
    r"como uma narradora|narradora de novela|voz calorosa|ritmo natural e fluido|"
    r"pausas naturais entre as frases|tranquilo,? de forma calorosa)\b",
    re.I,
)

def log(m): print(time.strftime("%H:%M:%S"), m, flush=True)

def log_err(m): print(time.strftime("%H:%M:%S"), m, flush=True, file=sys.stderr)

def sentences(text):
    text = re.sub(r"\s+", " ", text).strip()
    parts = re.split(r'(?<=[.!?…])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ"“—-])', text)
    return [p.strip() for p in parts if p.strip()]

cw = ep["cta_word"].strip().lower()
CTA = (f"Antes de continuar, um pedido rápido. Se você está gostando desta história, deixe o seu like, "
       f"compartilhe com alguém que precisa ouvir isso, se inscreva e siga o canal e toque no sininho para não perder os próximos episódios. "
       f"E escreva aqui nos comentários a palavra {cw}, para eu saber que você está acompanhando até aqui. "
       f"Agora, vamos voltar para a história.")
sents = sentences(ep["script"])
# chunks: first ~95 words (≈40-50 s), then CTA, then larger chunks
chunks, cur, wc, first = [], [], 0, True
for s in sents:
    cur.append(s); wc += len(s.split())
    if (first and wc >= int(os.environ.get("NOVELA_CTA_WORDS", "95"))) or (not first and wc >= int(os.environ.get("NOVELA_CHUNK_WORDS", "380"))):
        chunks.append({"kind": "story", "sents": cur}); cur, wc = [], 0
        if first: chunks.append({"kind": "cta", "sents": sentences(CTA)}); first = False
if cur: chunks.append({"kind": "story", "sents": cur})
log(f"{len(sents)} sentences -> {len(chunks)} chunks, voice={VOICE}")


def gemini_tts(text, dest):
    """Speak ONLY `text`. Style is passed in speechMetadata.style, never as a spoken preamble."""
    def body(with_style: bool):
        part = {"text": text}
        if with_style:
            part["speechMetadata"] = {"style": STYLE_META}
        return {
            "contents": [{"role": "user", "parts": [part]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}},
                    "languageCode": "pt-BR",
                },
            },
        }

    def write_audio(b: bytes, dest: Path):
        if b[:4] == b"RIFF":
            dest.write_bytes(b)
        else:
            with wave.open(str(dest), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(b)

    for model in MODELS:
        use_style = True
        for att in range(3):
            try:
                req = urllib.request.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    data=json.dumps(body(use_style)).encode(),
                    headers={"Content-Type": "application/json", "x-goog-api-key": KEY},
                )
                d = json.load(urllib.request.urlopen(req, timeout=120))
                p = d["candidates"][0]["content"]["parts"][0]["inlineData"]
                write_audio(base64.b64decode(p["data"]), dest)
                return model, True
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors="replace")[:800]
                log(f"{model} HTTP {e.code} {msg[:180]!r}")
                # Older TTS models may reject speechMetadata: retry with bare text (still no spoken style).
                if e.code == 400 and use_style and re.search(r"speechMetadata|speech_metadata|Invalid|unknown", msg, re.I):
                    log(f"{model}: speechMetadata not accepted, retrying with text-only (no spoken preamble)")
                    use_style = False
                    continue
                if e.code == 429 and "limit: 0" not in msg and "per day" not in msg:
                    m = re.search(r"retry in ([\d.]+)s", msg); time.sleep(float(m.group(1)) + 5 if m else 65); continue
                if e.code >= 500: time.sleep(15); continue
                log_err(f"HTTP {e.code} - {msg[:100]}")
                break
            except Exception as e:
                log_err(f"{model} {type(e).__name__}: {e}")
                time.sleep(10)
                if type(e).__name__ in ("URLError", "TimeoutError", "ConnectionError", "NewConnectionError"):
                    continue
                break
    return None, False


def edge_tts(text, dest):
    py = "/workspace/youtube-novelinha/test-video/.venv/bin/python"
    mp3 = dest.with_suffix(".mp3")
    subprocess.run([py, "-m", "edge_tts", "--voice", "pt-BR-ThalitaMultilingualNeural", "--rate=-5%", "--text", text, "--write-media", str(mp3)], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp3), "-ar", str(RATE), "-ac", "1", str(dest)], check=True)
    return "edge:pt-BR-ThalitaMultilingualNeural"


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout)

def silences(p):
    r = subprocess.run(["ffmpeg", "-i", str(p), "-af", "silencedetect=noise=-38dB:d=0.18", "-f", "null", "-"], capture_output=True, text=True).stderr
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r)]
    return list(zip(st, en))


def transcribe_check(path: Path, seconds: float = 16.0) -> dict:
    """Run tts_check.py with the sdenv interpreter (faster-whisper). Never spend TTS quota on this."""
    py = str(SDENV) if SDENV.exists() else sys.executable
    r = subprocess.run([py, str(CHECK_PY), str(path), str(seconds)], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        log(f"tts_check failed rc={r.returncode} err={(r.stderr or '')[-300:]}")
        return {"ok": False, "text": "", "cut_at": None, "error": r.stderr}
    line = (r.stdout or "").strip().splitlines()[-1]
    return json.loads(line)


def trim_wav(src: Path, start: float, dest: Path | None = None) -> Path:
    """Drop [0, start) — the leaked spoken preamble — and keep a 40 ms fade-in."""
    dest = dest or src
    tmp = dest.with_suffix(".trim.wav")
    fade = 0.04
    start = max(0.0, start - 0.04)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src),
         "-af", f"afade=t=in:d={fade}", "-ar", str(RATE), "-ac", "1", str(tmp)],
        check=True,
    )
    tmp.replace(dest)
    return dest


def ensure_clean(dest: Path, label: str, allow_regen: bool, text_for_regen: str | None, engine_so_far):
    """Transcribe the start of dest; trim leaked instructions; optionally regenerate. Returns (ok, engine)."""
    rec = transcribe_check(dest, 24.0)
    if rec.get("ok"):
        log(f"{label} check ok")
        return True, engine_so_far
    cut = rec.get("cut_at")
    preview = (rec.get("text") or "")[:180]
    log(f"{label} SPOKE INSTRUCTIONS (will trim, not leave in the video): {preview!r}")
    if isinstance(cut, (int, float)) and cut > 0.4:
        bak = dest.with_suffix(dest.suffix + ".instr.bak")
        if not bak.exists():
            shutil.copy2(dest, bak)
        trim_wav(dest, float(cut), dest)
        rec2 = transcribe_check(dest, 15.0)
        if rec2.get("ok"):
            log(f"{label} trimmed {cut:.2f}s of instruction, now clean")
            return True, engine_so_far
        log(f"{label} still dirty after trim: {(rec2.get('text') or '')[:160]!r}")
        cut2 = rec2.get("cut_at")
        if isinstance(cut2, (int, float)) and cut2 > 0.4:
            trim_wav(dest, float(cut2), dest)
            rec3 = transcribe_check(dest, 15.0)
            if rec3.get("ok"):
                log(f"{label} second trim {cut2:.2f}s, now clean")
                return True, engine_so_far
    if not allow_regen or text_for_regen is None:
        log(f"{label} left dirty (regen disabled or no cut point); refusing to mix this chunk as-is")
        return False, engine_so_far
    log(f"{label} regenerating without a spoken preamble (costs 1 TTS request)")
    dest.unlink(missing_ok=True)
    m, success = gemini_tts(text_for_regen, dest)
    if not success or m is None:
        return False, engine_so_far
    rec4 = transcribe_check(dest, 15.0)
    if rec4.get("ok"):
        dest.with_suffix(".model").write_text(m)
        return True, m
    log(f"{label} regen still spoke instructions: {(rec4.get('text') or '')[:160]!r}")
    cut = rec4.get("cut_at")
    if isinstance(cut, (int, float)) and cut > 0.4:
        trim_wav(dest, float(cut), dest)
        rec5 = transcribe_check(dest, 15.0)
        if rec5.get("ok"):
            dest.with_suffix(".model").write_text(m)
            return True, m
    log_err(f"{label} regen failed after trim, leaving chunk dirty")
    return False, engine_so_far


engine = None
use_edge = os.environ.get("NOVELA_TTS") == "edge"
allow_regen = os.environ.get("NOVELA_NO_REGEN") != "1"
dirty = []
for i, ch in enumerate(chunks):
    dest = W / f"c{i:02d}.wav"
    label = f"chunk {i+1}/{len(chunks)} {ch['kind']}"
    text = " ".join(ch["sents"])
    if not (dest.exists() and dest.stat().st_size > 20000):
        m, success = (None, True) if use_edge else gemini_tts(text, dest)
        if not success:
            log_err(f"Gemini TTS failed for chunk {i+1}, switching ALL chunks to edge-tts for a consistent voice")
            use_edge = True
            for f in W.glob("c*.wav"):
                f.unlink()
            os.execvpe(sys.executable, [sys.executable] + sys.argv, {**os.environ, "NOVELA_TTS": "edge"})
        if m is None:
            if not use_edge:
                log("Gemini TTS unavailable -> switching ALL chunks to edge-tts for a consistent voice")
                use_edge = True
                for f in W.glob("c*.wav"):
                    f.unlink()
                os.execvpe(sys.executable, [sys.executable] + sys.argv, {**os.environ, "NOVELA_TTS": "edge"})
            m = edge_tts(text, dest)
        engine = m
        dest.with_suffix(".model").write_text(m)
        log(f"{label} ok {dur(dest):.1f}s via {m}")
        if not use_edge:
            time.sleep(8)
    else:
        log(f"{label} reusing {dest.name} ({dur(dest):.1f}s)")
    ok, engine = ensure_clean(dest, label, allow_regen and not use_edge, text, engine)
    if not ok:
        dirty.append(dest.name)
    ch["engine"] = engine

if dirty:
    raise SystemExit(f"REFUSING to assemble: dirty chunks after check/trim: {dirty}")

# assemble + align
LEAD, GAP, CTAGAP = 0.6, 0.45, 0.8
timeline, files, t = [], [], LEAD
for i, ch in enumerate(chunks):
    f = W / f"c{i:02d}.wav"; D = dur(f); sil = silences(f)
    s0 = sil[0][1] if sil and sil[0][0] < 0.05 else 0.0
    s1 = sil[-1][0] if sil and sil[-1][1] >= D - 0.05 else D
    inner = [(a, b) for a, b in sil if a > s0 + 0.2 and b < s1 - 0.2]
    n = len(ch["sents"]); lens = [len(s) for s in ch["sents"]]; tot = sum(lens)
    bounds, used, last = [], set(), s0
    for k in range(1, n):
        exp = s0 + (s1 - s0) * sum(lens[:k]) / tot
        cands = [(abs((a + b) / 2 - exp), j) for j, (a, b) in enumerate(inner) if j not in used and a > last]
        if cands:
            _, j = min(cands)
            if abs((inner[j][0] + inner[j][1]) / 2 - exp) < 4.0:
                used.add(j); bounds.append(inner[j]); last = inner[j][1]; continue
        bounds.append((exp - 0.05, exp + 0.05)); last = exp
    starts = [s0] + [b for a, b in bounds]; ends = [a for a, b in bounds] + [s1]
    gap_before = CTAGAP if ch["kind"] == "cta" or (i > 0 and chunks[i - 1]["kind"] == "cta") else GAP
    if i > 0:
        t += gap_before
        # After trimming a leaked preamble, the first story chunk can end before 60 s.
        # Hold the CTA so it still starts around the one-minute mark.
        if ch["kind"] == "cta" and t < 40:
            t = 42.0
    for s, a, b in zip(ch["sents"], starts, ends):
        timeline.append({"text": s, "start": round(t + a - s0, 3), "end": round(t + b - s0, 3), "kind": ch["kind"]})
    files.append((f, s0, s1, t)); t += (s1 - s0)
total = t + 0.5
inputs, filt = [], []
for k, (f, s0, s1, off) in enumerate(files):
    inputs += ["-i", str(f)]
    filt.append(f"[{k}:a]atrim={s0:.3f}:{s1:.3f},asetpts=PTS-STARTPTS,aresample={RATE},adelay={int(off*1000)}:all=1[a{k}]")
filt.append("".join(f"[a{k}]" for k in range(len(files))) + f"amix=inputs={len(files)}:normalize=0:duration=longest,apad=whole_dur={total:.3f},atrim=0:{total:.3f}[o]")
subprocess.run(["ffmpeg", "-y", "-v", "error"] + inputs + ["-filter_complex", ";".join(filt), "-map", "[o]", "-ac", "1", "-ar", str(RATE), str(out/"narration.wav")], check=True)
cta = [x for x in timeline if x["kind"] == "cta"]
info = {
    "engine": engine,
    "voice": VOICE if engine and not str(engine).startswith("edge") else engine,
    "duration": round(total, 2),
    "cta_start": cta[0]["start"], "cta_end": cta[-1]["end"], "cta_word": cw,
    "sentences": timeline,
    "style_in_text": False,
    "style_field": "speechMetadata.style",
}
(out/"timings.json").write_text(json.dumps(info, ensure_ascii=False, indent=1))
log(f"narration ok dur={total:.1f}s cta={info['cta_start']:.1f}-{info['cta_end']:.1f}s engine={engine}")
