#!/usr/bin/env python3
"""Transcribe the start of a TTS wav and detect spoken style/instruction leakage.

RULE: style/voice instructions must NEVER be narrated. Every chunk must pass this
check before it is mixed into the episode.

Usage:
  tts_check.py WAV [seconds=15]   -> prints JSON {ok, text, cut_at, words}
Exit 0 always; ok=false if instruction words are heard.
"""
from __future__ import annotations
import json, re, subprocess, sys
from pathlib import Path

# Words/phrases that only appear in our style preamble, not in story/CTA.
# Keep this list tight so story words like "dramática" in-plot don't false-positive
# unless they sit in the known preamble pattern at the start.
INSTR_RE = re.compile(
    r"\b(leia em portugu[eê]s|leia exatamente o texto|sem acrescentar nada|"
    r"como uma narradora|narradora de novela|voz calorosa|ritmo natural e fluido|"
    r"pausas naturais entre as frases|tranquilo,? de forma calorosa)\b",
    re.I,
)
# End of the leaked preamble: last "nada" (from "sem acrescentar nada") before story.
PREAMBLE_END_RE = re.compile(r"\bsem acrescentar nada\b|\bleia exatamente o texto\b", re.I)

def load_audio(path: Path, seconds: float, sr: int = 16000):
    import numpy as np
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-t", str(seconds), "-i", str(path),
         "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
    )
    return np.frombuffer(raw, dtype=np.float32)

def transcribe_start(path: Path, seconds: float = 24.0) -> dict:
    from faster_whisper import WhisperModel
    # Reuse a process-level model when called repeatedly from tts.py via this CLI.
    model = WhisperModel("small", device="cpu", compute_type="int8")
    audio = load_audio(path, seconds)
    segs, _ = model.transcribe(audio, language="pt", word_timestamps=True, vad_filter=False)
    words, parts = [], []
    for s in segs:
        parts.append(s.text)
        if s.words:
            for w in s.words:
                words.append({"w": w.word, "start": round(w.start, 3), "end": round(w.end, 3)})
    text = " ".join(p.strip() for p in parts)
    cut_at = None
    if INSTR_RE.search(text) and words:
        # Cut at the first word after the preamble's "nada."
        nada_hits = [i for i, w in enumerate(words) if re.search(r"^nada\.?$", w["w"].strip(), re.I)]
        if nada_hits and nada_hits[0] + 1 < len(words):
            cut_at = words[nada_hits[0] + 1]["start"]
        else:
            # fallback: first word after the instruction regex span, approx by finding
            # the last instruction-ish word then the next one.
            last_i = 0
            for i, w in enumerate(words):
                if re.search(r"leia|portugu|narradora|calorosa|fluido|acrescentar|nada", w["w"], re.I):
                    last_i = i
            if last_i + 1 < len(words):
                cut_at = words[last_i + 1]["start"]
    return {
        "ok": not bool(INSTR_RE.search(text)),
        "text": text,
        "cut_at": cut_at,
        "seconds": seconds,
        "words": words,
    }

def main() -> int:
    path = Path(sys.argv[1])
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 24.0
    rec = transcribe_start(path, seconds)
    slim = {k: rec[k] for k in ("ok", "text", "cut_at", "seconds")}
    print(json.dumps(slim, ensure_ascii=False))
    Path("/tmp/ttsfix").mkdir(exist_ok=True)
    Path("/tmp/ttsfix/last_check.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
