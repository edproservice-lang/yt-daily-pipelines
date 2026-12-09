#!/usr/bin/env bash
# One command per episode:  make_episode.sh OUTDIR ["tema opcional"]
# Steps (each resumable; finished outputs are reused): story (Gemini text, TV Receitas key) -> storyboard (Gemini text)
# -> images (local RealVisXL Lightning) + narration (Gemini TTS, TV Receitas key) in parallel -> render -> thumb/meta -> 5 Shorts.
# Never uploads. Free tools only.
set -euo pipefail
OUT="$(realpath -m "$1")"; THEME="${2:-}"; P=/workspace/youtube-novelinha/pipeline; PY=/workspace/youtube-novelinha/sdenv/venv/bin/python
mkdir -p "$OUT"; cd "$OUT"
[ -s episode.json ] || python3 $P/gen_episode.py "$OUT" ${THEME:+"$THEME"}
[ -s storyboard.json ] || python3 $P/storyboard.py "$OUT" 50
python3 $P/build_jobs.py "$OUT"
MALLOC_ARENA_MAX=2 $PY $P/sd_images.py "$OUT/images/jobs.json" > "$OUT/images/sd.log" 2>&1 & SD=$!
[ -s timings.json ] || python3 $P/tts.py "$OUT" > "$OUT/tts.log" 2>&1
wait $SD
$PY $P/render.py "$OUT" > "$OUT/render.log" 2>&1
$PY $P/finish.py "$OUT"
$PY $P/shorts.py "$OUT" > "$OUT/shorts.log" 2>&1
# queue all 5 TikTok-version Shorts (01_tiktok.mp4 …) for the free robot; never blocks the pipeline
python3 /workspace/tiktok-shorts-bot/enqueue.py --account desfecho --shorts-dir "$OUT/shorts" --date "$(date +%F)" --pick 1,2,3,4,5 > "$OUT/tiktok_enqueue.log" 2>&1 || true
echo "DONE: $OUT/video.mp4  +  $OUT/shorts/"
