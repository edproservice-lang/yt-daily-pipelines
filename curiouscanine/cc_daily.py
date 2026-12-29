#!/usr/bin/env python3
import os
import sys
import json
import argparse
import datetime
import subprocess
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
import math

REPO = Path(__file__).resolve().parents[1]
sys.path.extend([str(REPO), str(REPO / "curiouscanine")])

from common.ai import generate_json
from common.vision_check import check_image
import imgs
import media

def log(msg):
    print(f"[cc_daily] {msg}")

def main():
    parser = argparse.ArgumentParser(description="Generate daily Curious Canine Facts episode")
    parser.add_argument("--date", default=datetime.date.today().isoformat(), help="Episode date YYYY-MM-DD")
    parser.add_argument("--workdir", help="Working directory override")
    parser.add_argument("--topic", help="Optional forced topic/title")
    parser.add_argument("--dry-state", action="store_true", help="Do not update state/ (titles, used images)")
    args = parser.parse_args()

    date_str = args.date
    workdir = Path(args.workdir) if args.workdir else REPO / "work" / "curiouscanine" / date_str
    workdir.mkdir(parents=True, exist_ok=True)
    audio_dir = workdir / "audio"
    img_dir = workdir / "img"
    audio_dir.mkdir(exist_ok=True)
    img_dir.mkdir(exist_ok=True)

    state_used = REPO / "state" / "curiouscanine" / "used_images.txt"
    work_used = workdir / "used_images.txt"
    if not work_used.exists() and state_used.exists():
        work_used.write_text(state_used.read_text())

    os.chdir(workdir)
    fixes = []

    # Step 1: script.json & extra.json
    script_path = Path("script.json")
    extra_path = Path("extra.json")
    if not script_path.exists() or not extra_path.exists():
        log("Step 1: Generating script and extra JSON...")
        titles_file = REPO / "state" / "curiouscanine" / "titles.txt"
        done_titles = []
        if titles_file.exists():
            done_titles = [l.strip() for l in titles_file.read_text().splitlines() if l.strip()]
        
        insights_file = REPO / "insights" / "curiouscanine" / "insights.md"
        insights_text = insights_file.read_text() if insights_file.exists() else "No specific insights provided."

        forced_topic = args.topic
        prompt = f"""Write a YouTube narration script for the English faceless channel Curious Canine Facts.
Done topics to AVOID completely: {json.dumps(done_titles)}
Insights / testing themes to prefer: {insights_text}
{"Forced topic to use: " + forced_topic if forced_topic else "Pick a new everyday dog-behaviour topic not in the done list (prefer themes like sniffing, tail, sleep, barking, pawing, yawning, tilting head, etc.)."}
Title pattern: "Why Does Your Dog <behaviour>? (What It Really Means)"

Rules:
- Total spoken narration 730 to 790 words (about 4.5 to 5 minutes, strictly under 5:30). Friendly, warm, curious tone, speaking directly to the viewer about "your dog".
- Only well-established, accurate, cautious facts about dog behavior. No numbers or statistics at all, no study names, no medical or veterinary claims, no diagnoses, no warnings or downsides, nothing esoteric or spiritual, no other channels.
- Section 1 (hook, 95 to 110 words, count carefully): open IN A LIVED SCENE with the viewer's own dog. Then one sentence saying what this video explains, then immediately the first accurate fact, then a tease that the usual explanation is incomplete.
- Section 2 (call to action, 25 to 38 words, nothing else in it): one short natural line asking viewers to like, share, comment, subscribe to the channel and tap the bell, and to comment a single uppercase word (letters only, e.g. BARK or SLEEP) if their dog does this too. This uppercase word must appear exactly once in this section.
- Sections 3 to 9: the reasons and tips, each 75 to 92 words, each self-contained, none of them mentioning liking, subscribing, commenting or the uppercase word. Each opens with a short punchy sentence about "your dog".
- Final section (55 to 70 words): warm wrap-up; ask viewers to tell in the comments when their dog does this the most, and remind them once more to comment the uppercase word (exactly once here).
- Narration must be plain spoken prose only: no headings, no stage directions, no brackets, no emojis, no lists, no "[music]", no "Section" words.
Return ONLY valid JSON with keys:
- "title": string
- "word": one UPPERCASE word, letters only (e.g. "SLEEP")
- "description_intro": 2 sentences, first contains the main search phrase (e.g. "why does my dog ...")
- "tags": list of 15 strings
- "sections": list of exactly 10 objects with keys "heading" (2-5 words), "text" (narration), "query" (2-3 word stock photo search showing a dog)
- "thumb_lines": list of 2 short UPPERCASE lines, each max 14 characters (e.g. ["YOUR DOG", "BARKS AT NOTHING?"])
- "pinned_comment": one friendly question + "comment WORD"
- "shorts": list of exactly 5 objects with keys "title" (max 60 chars, starts with "Why your dog" or "Your dog", ends with " #shorts") and "blurb" (one sentence + 1 emoji)
"""
        parsed = None
        provider = "unknown"
        for attempt in range(2):
            try:
                parsed, provider = generate_json(prompt, max_tokens=12000, temperature=0.8)
                if isinstance(parsed, dict) and "sections" in parsed and len(parsed["sections"]) == 10:
                    break
            except Exception as e:
                log(f"Attempt {attempt+1} generate_json failed: {e}")
        
        if not parsed or not isinstance(parsed, dict) or "sections" not in parsed:
            raise RuntimeError("Failed to generate valid script JSON from AI model.")

        if len(parsed["sections"]) != 10:
            fixes.append(f"Section count was {len(parsed['sections'])}, trimming/padding to 10.")
            if len(parsed["sections"]) > 10:
                parsed["sections"] = parsed["sections"][:10]
            else:
                while len(parsed["sections"]) < 10:
                    parsed["sections"].append({"heading": "More Details", "text": "Your dog expresses affection in many subtle ways every single day.", "query": "dog relaxing at home"})

        raw_word = parsed.get("word", "DOG")
        word = re.sub(r'[^A-Z]', '', str(raw_word).upper())
        if not word:
            word = "DOG"
            fixes.append("Word was empty or invalid, defaulted to DOG.")

        # Clean narration texts
        for idx, sec in enumerate(parsed["sections"]):
            txt = sec["text"]
            txt = re.sub(r'\[.*?\]', '', txt)
            txt = re.sub(r'\(.*?\)', '', txt)
            txt = re.sub(r'\bSection\b', '', txt, flags=re.IGNORECASE)
            # remove emojis
            txt = ''.join(c for c in txt if not (0x1F300 <= ord(c) <= 0x1F9FF or 0x2600 <= ord(c) <= 0x27BF))
            sec["text"] = " ".join(txt.split())

        # Word counts check & rewrite if needed
        # ranges: idx0 95-110, idx1 25-38, idx2-8 75-92, idx9 55-70 (target ~750 words -> ~4:50 total with outro, <= 5:30)
        ranges = [(95, 110), (25, 38)] + [(75, 92)] * 7 + [(55, 70)]
        for idx, (min_w, max_w) in enumerate(ranges):
            words_in_sec = parsed["sections"][idx]["text"].split()
            cnt = len(words_in_sec)
            target_min = min_w * 0.92
            target_max = max_w * 1.08
            if not (target_min <= cnt <= target_max):
                fixes.append(f"Section {idx} word count {cnt} out of range [{min_w}, {max_w}], rewriting...")
                rew_prompt = f"Rewrite ONLY this section narration text to be between {min_w} and {max_w} words while keeping its meaning and tone. It is spoken narration for a friendly dog-behaviour YouTube video: plain prose only, speak to the viewer about \"your dog\", no numbers or statistics, no study names, no medical or veterinary claims, no warnings or downsides, no headings, brackets or emojis. Keep any word written in capitals exactly as it is.\nOriginal text: {parsed['sections'][idx]['text']}\nReturn ONLY JSON: {{\"text\": \"rewritten text\"}}"
                try:
                    rew_res, _ = generate_json(rew_prompt, max_tokens=3000, temperature=0.7)
                    if isinstance(rew_res, dict) and "text" in rew_res:
                        new_txt = rew_res["text"]
                        if abs(len(new_txt.split()) - (min_w + max_w)/2) < abs(cnt - (min_w + max_w)/2):
                            parsed["sections"][idx]["text"] = new_txt
                except Exception as e:
                    log(f"Section {idx} rewrite failed: {e}")

        # Total word-count cap guard (keep long video strictly <= 5:30 including 20s outro)
        total_w = sum(len(s["text"].split()) for s in parsed["sections"])
        if total_w > 810:
            fixes.append(f"Total word count {total_w} > 810, trimming longest body sections...")
            body_order = sorted(range(2, 9), key=lambda k: len(parsed["sections"][k]["text"].split()), reverse=True)
            for idx in body_order:
                if total_w <= 790:
                    break
                cur_cnt = len(parsed["sections"][idx]["text"].split())
                if cur_cnt <= 78:
                    continue
                trim_prompt = (
                    f"Shorten ONLY this section narration text to 70-78 words while keeping its main insight and warm tone. "
                    f"Plain spoken prose about \"your dog\", no numbers/statistics/study names/medical claims/headings/emojis.\n"
                    f"Original text: {parsed['sections'][idx]['text']}\n"
                    f"Return ONLY JSON: {{\"text\": \"shortened text\"}}"
                )
                try:
                    rew_res, _ = generate_json(trim_prompt, max_tokens=2000, temperature=0.6)
                    if isinstance(rew_res, dict) and "text" in rew_res:
                        new_txt = " ".join(str(rew_res["text"]).split())
                        if len(new_txt.split()) < cur_cnt:
                            parsed["sections"][idx]["text"] = new_txt
                            total_w = sum(len(s["text"].split()) for s in parsed["sections"])
                except Exception as e:
                    log(f"Section {idx} total-cap trim failed: {e}")

        # Section 1 (CTA) enforcement
        cta_text = parsed["sections"][1]["text"]
        has_required = all(w in cta_text.lower() for w in ["like", "share", "comment", "subscribe", "bell"])
        word_count_in_cta = cta_text.upper().count(word)
        if not has_required or word_count_in_cta != 1:
            fixes.append("Enforced standard CTA text for section 1.")
            parsed["sections"][1]["text"] = f"If you're enjoying this, give the video a like, share it with a fellow dog lover, leave a comment, subscribe to the channel and tap the bell. And if your dog does this too, comment the word {word} below."

        # Final section enforcement
        final_text = parsed["sections"][9]["text"]
        if word not in final_text.upper():
            fixes.append("Appended word to final section.")
            parsed["sections"][9]["text"] = final_text.rstrip('.') + f" And don't forget to comment {word} below."

        # Ensure uppercase word doesn't appear in sections 2-8 (replace with lowercase)
        for idx in range(2, 9):
            t = parsed["sections"][idx]["text"]
            # replace exact uppercase word if present
            t = re.sub(r'\b' + word + r'\b', word.lower(), t)
            parsed["sections"][idx]["text"] = t

        def apply_grammar_fix(text):
            if not isinstance(text, str):
                return text
            def repl(m):
                matched = m.group(0)
                head_word = m.group(4)
                if head_word.lower() == 'heads':
                    prefix = text[:m.start()]
                    last_delim = max(prefix.rfind('.'), prefix.rfind('?'), prefix.rfind('!'), prefix.rfind('\n'))
                    sentence_prefix = prefix[last_delim + 1:]
                    if re.search(r'\bdogs\b', sentence_prefix, re.IGNORECASE):
                        return matched
                start_idx = len(m.group(1) + m.group(2))
                end_idx = len(matched) - len(m.group(3) + m.group(4))
                their_part = matched[start_idx:end_idx]
                replacement_their = 'Its' if their_part and their_part[0].isupper() else 'its'
                fixed_sub = m.group(1) + m.group(2) + replacement_their + m.group(3) + m.group(4)
                if fixed_sub != matched:
                    fixes.append(f"Grammar fix: '{matched}' -> '{fixed_sub}'")
                return fixed_sub
            pattern = re.compile(r'\b(tilt|tilts|tilting|Tilt|Tilts|Tilting)(\s+)their(\s+)(head|heads)\b', re.IGNORECASE)
            return pattern.sub(repl, text)

        parsed["title"] = apply_grammar_fix(parsed.get("title", ""))
        parsed["description_intro"] = apply_grammar_fix(parsed.get("description_intro", ""))

        # Shorts titles enforcement & grammar fix
        shorts = parsed.get("shorts", [])
        if not isinstance(shorts, list):
            shorts = []
        cleaned_shorts = []
        for s in shorts:
            stitle = str(s.get("title", "Your dog behavior #shorts"))
            if not stitle.endswith(" #shorts"):
                stitle = stitle.replace("#shorts", "").strip() + " #shorts"
            if len(stitle) > 70:
                stitle = stitle[:66] + " #shorts"
            stitle = apply_grammar_fix(stitle)
            blurb = apply_grammar_fix(str(s.get("blurb", "Watch this! 🐶")))
            cleaned_shorts.append({"title": stitle, "blurb": blurb})
        while len(cleaned_shorts) < 5:
            def_stitle = f"Why your dog does this {len(cleaned_shorts)+1} #shorts"
            cleaned_shorts.append({"title": apply_grammar_fix(def_stitle), "blurb": "Amazing dog facts! 🐾"})
        parsed["shorts"] = cleaned_shorts[:5]

        pinned_comment = apply_grammar_fix(parsed.get("pinned_comment", f"Tell us your thoughts below and comment {word}!"))

        # Save script.json and extra.json
        script_data = {
            "title": parsed["title"],
            "description": parsed["description_intro"],
            "tags": parsed["tags"],
            "sections": parsed["sections"]
        }
        script_path.write_text(json.dumps(script_data, indent=1, ensure_ascii=False))

        extra_data = {
            "word": word,
            "thumb_lines": parsed.get("thumb_lines", ["YOUR DOG", "WATCH THIS"]),
            "pinned_comment": pinned_comment,
            "shorts": parsed["shorts"],
            "provider": provider
        }
        extra_path.write_text(json.dumps(extra_data, indent=1, ensure_ascii=False))
        log("Step 1 complete: script.json and extra.json written.")
    else:
        log("Step 1 skipped (script.json & extra.json exist).")

    # Load extra.json for word
    extra_data = json.loads(extra_path.read_text())
    word = extra_data["word"]

    # Step 2: Narration (tts.py)
    timings_path = Path("timings.json")
    if not timings_path.exists():
        log("Step 2: Running TTS generation...")
        subprocess.run([sys.executable, str(REPO / "curiouscanine" / "tts.py")], check=True)
        log("Step 2 complete.")
    else:
        log("Step 2 skipped (timings.json exists).")

    # Step 3: Images & Vision Check
    vision_done_path = Path("img/vision_done")
    manifest_path = Path("img/manifest.json")
    script_data = json.loads(script_path.read_text())
    
    def _exact_section_needs():
        """Compute exact image_count needed per section from actual TTS audio durations (matches render.py)."""
        chunks_data = json.loads(Path("chunks.json").read_text())
        secof = chunks_data["secof"]
        gap = 0.25
        starts = []
        t = 0.0
        for i in range(len(secof)):
            cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f'audio/c{i:02d}.mp3']
            r = subprocess.run(cmd, capture_output=True, text=True)
            d = float(r.stdout.strip() or 0.0)
            starts.append(t)
            t += d + gap
        total_audio = t
        # Match render.py section_windows(list(range(len(secof))), total_audio)
        secs_win = []
        for idx_c, sid in enumerate(secof):
            if not secs_win or secs_win[-1][0] != sid:
                secs_win.append([sid, starts[idx_c], None])
        for k in range(len(secs_win)):
            secs_win[k][2] = secs_win[k + 1][1] if k + 1 < len(secs_win) else total_audio
        needs = [media.needed_images_for_text(s.get("text") or "") for s in script_data["sections"]]
        for sid, a, b in secs_win:
            if 0 <= sid < len(needs):
                needs[sid] = media.image_count(max(0.1, b - a))
        log(f"Actual TTS narration duration: {total_audio:.1f}s (+ ~20s outro = {total_audio + 20:.1f}s); exact section image needs: {needs}")
        return needs

    if not vision_done_path.exists() or not manifest_path.exists():
        log("Step 3: Fetching images and running vision checks...")
        exact_needs = _exact_section_needs()
        # Fetch +1 spare per section so a single vision rejection doesn't create a deficit
        fetch_needs = [n + 1 for n in exact_needs]
        res = imgs.fetch_sections(script_data["sections"], needs=fetch_needs)
        manifest = res.get("manifest", {})

        rejected_dir = Path("img_rejected")
        rejected_dir.mkdir(exist_ok=True)
        rejected_keys_path = rejected_dir / "rejected_keys.txt"
        rejected_keys = set()
        if rejected_keys_path.exists():
            rejected_keys = set(rejected_keys_path.read_text().splitlines())

        images_rejected_count = 0
        images_refilled_count = 0

        sources = imgs.available_sources()
        source_keys = {s[0]: s[1] for s in sources}
        used_keys = media.load_used() | {r.get("key") for r in manifest.values() if isinstance(r, dict) and r.get("key")} | rejected_keys

        # Vision check initial manifest
        for fname, rec in list(manifest.items()):
            fpath = workdir / "img" / fname
            if fpath.exists():
                si = int(fname[1:3])
                ok, reason = check_image(
                    str(fpath),
                    script_data["title"],
                    script_data["sections"][si]["query"],
                    require="a real photograph of a dog (a person may also appear)",
                )
                if not ok:
                    log(f"Image {fname} rejected: {reason}")
                    images_rejected_count += 1
                    if rec.get("key"):
                        rejected_keys.add(rec["key"])
                        used_keys.add(rec["key"])
                    dest_rej = rejected_dir / fname
                    if fpath.exists():
                        fpath.rename(dest_rej)
                    del manifest[fname]

        # Ensure EVERY section meets its exact audio-duration image requirement (not just rejected ones)
        for si, sec in enumerate(script_data["sections"]):
            existing_files = [
                f for f in manifest.keys()
                if f.startswith(f"s{si:02d}_") and (workdir / "img" / f).exists()
            ]
            deficit = max(0, exact_needs[si] - len(existing_files))
            if deficit <= 0:
                continue
            log(f"Section {si:02d} has {len(existing_files)}/{exact_needs[si]} approved images -> refilling {deficit}...")
            q = (sec.get("query") or "dog").strip()
            for item in imgs.refill_section_candidates(q, used_keys, sources=sources, extra_queries=["happy dog at home"]):
                if deficit <= 0:
                    break
                key = item.get("key")
                if not key or key in used_keys:
                    continue
                used_keys.add(key)
                existing_ks = [
                    int(f.split('_')[1].split('.')[0])
                    for f in manifest.keys()
                    if f.startswith(f"s{si:02d}_")
                ]
                k = max(existing_ks) + 1 if existing_ks else 0
                fname = f"s{si:02d}_{k}.jpg"
                fpath = workdir / "img" / fname
                url = imgs.resolve_download_url(item, source_keys)
                if not imgs.download(url, str(fpath)):
                    fpath.unlink(missing_ok=True)
                    continue
                ok, reason = check_image(
                    str(fpath),
                    script_data["title"],
                    q,
                    require="a real photograph of a dog (a person may also appear)",
                )
                if ok:
                    new_rec = {kk: vv for kk, vv in item.items() if kk not in {"url", "download_location", "_unsplash_key"}}
                    new_rec["credit"] = imgs._credit_line(new_rec)
                    manifest[fname] = new_rec
                    images_refilled_count += 1
                    deficit -= 1
                else:
                    log(f"Refill candidate {key} for s{si:02d} rejected: {reason}")
                    rejected_keys.add(key)
                    fpath.unlink(missing_ok=True)
            if deficit > 0:
                log(f"WARNING: Section {si:02d} still short by {deficit} image(s) after exhaustive multi-source refill.")

        rejected_keys_path.write_text("\n".join(sorted(k for k in rejected_keys if k)))

        # Finalize manifest records (drop url if any, ensure credit)
        for fname, rec in manifest.items():
            if "url" in rec:
                del rec["url"]
            if "credit" not in rec or not rec["credit"]:
                rec["credit"] = imgs._credit_line(rec)

        manifest_path.write_text(json.dumps(manifest, indent=1))
        imgs.write_credits(manifest)
        vision_done_path.touch()
        counts = [len([f for f in manifest if f.startswith(f"s{i:02d}_")]) for i in range(len(script_data["sections"]))]
        log(f"Step 3 complete. Approved per section: {counts} (needed: {exact_needs}). Rejected: {images_rejected_count}, Refilled: {images_refilled_count}.")
    else:
        log("Step 3 skipped (vision_done exists).")

    # Step 4: shorts_plan.json
    shorts_plan_path = Path("shorts_plan.json")
    if not shorts_plan_path.exists():
        log("Step 4: Planning shorts...")
        OVERHEAD = 3.0
        chunks_data = json.loads(Path("chunks.json").read_text())
        texts = chunks_data["texts"]
        secof = chunks_data["secof"]
        dur = []
        for i in range(len(texts)):
            cmd = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f'audio/c{i:02d}.mp3']
            res = subprocess.run(cmd, capture_output=True, text=True)
            dur.append(float(res.stdout.strip() if res.stdout.strip() else 0.0))

        scores = []
        for si in range(2, 9):
            chunk_ids = [i for i, s in enumerate(secof) if s == si]
            if not chunk_ids:
                continue
            
            # consider every contiguous run of chunks that starts at the section's first chunk (prefix)
            prefixes = []
            for end_i in range(1, len(chunk_ids) + 1):
                prefixes.append(chunk_ids[:end_i])
            
            valid_prefixes = []
            for r in prefixes:
                spoken_dur = sum(dur[c] for c in r) + 0.35 * len(r)
                if 15.0 <= spoken_dur <= 22.0:
                    valid_prefixes.append((r, spoken_dur))
            
            if valid_prefixes:
                candidate_runs = valid_prefixes
            else:
                # AND every contiguous run starting at a later chunk of the same section only if needed
                later_runs = []
                for start_i in range(1, len(chunk_ids)):
                    for end_i in range(start_i + 1, len(chunk_ids) + 1):
                        r = chunk_ids[start_i:end_i]
                        spoken_dur = sum(dur[c] for c in r) + 0.35 * len(r)
                        later_runs.append((r, spoken_dur))
                
                valid_later = [(r, d) for r, d in later_runs if 15.0 <= d <= 22.0]
                if valid_later:
                    candidate_runs = valid_later
                else:
                    # if none, choose the run closest to the middle 18.5
                    all_runs = [(r, sum(dur[c] for c in r) + 0.35 * len(r)) for r in prefixes] + later_runs
                    if all_runs:
                        all_runs.sort(key=lambda x: abs(x[1] - 18.5))
                        candidate_runs = [all_runs[0]]
                    else:
                        candidate_runs = []

            if not candidate_runs:
                continue

            best_run_data = min(candidate_runs, key=lambda x: 0.0 if 15.0 <= x[1] <= 22.0 else abs(x[1] - 18.5))
            chosen = best_run_data[0]
            spoken_dur = best_run_data[1]
            score = 0.0 if (15.0 <= spoken_dur <= 22.0) else abs(spoken_dur - 18.5)
            scores.append((score, si, chosen))

        scores.sort(key=lambda x: x[0])
        best_5 = sorted(scores[:5], key=lambda x: x[1]) # sort by section index

        shorts_plan = []
        for _, si, chosen in best_5:
            shorts_plan.append({
                "chunks": chosen,
                "endcard": "Link to the full video below ↓",
                "label": "Full video below ↓"
            })
        shorts_plan_path.write_text(json.dumps(shorts_plan, indent=1))
        log("Step 4 complete: shorts_plan.json written.")
    else:
        log("Step 4 skipped (shorts_plan.json exists).")

    # Step 5: Render long and shorts
    long_mp4 = Path("long.mp4")
    short5_mp4 = Path("short5.mp4")
    if not long_mp4.exists() or not short5_mp4.exists():
        log("Step 5: Rendering video (long & shorts)...")
        env = dict(os.environ, CC_WORD=word)
        subprocess.run([sys.executable, str(REPO / "curiouscanine" / "render.py"), "long"], env=env, check=True)

        cc_music = ""
        music_used_path = Path("music_used.txt")
        if music_used_path.exists():
            lines = [l.strip() for l in music_used_path.read_text().splitlines() if l.startswith("long.mp4")]
            if lines:
                track = lines[-1].split('\t')[-1].strip()
                cand1 = Path("/workspace/music-library/curiouscanine") / track
                cand2 = REPO / "curiouscanine" / "music" / track
                if cand1.exists():
                    cc_music = str(cand1)
                elif cand2.exists():
                    cc_music = str(cand2)

        if cc_music:
            env["CC_MUSIC"] = cc_music

        subprocess.run([sys.executable, str(REPO / "curiouscanine" / "render.py"), "shorts"], env=env, check=True)
        log("Step 5 complete.")
    else:
        log("Step 5 skipped (long.mp4 & short5.mp4 exist).")

    # Step 6: Thumbnail (thumb.jpg)
    thumb_path = Path("thumb.jpg")
    if not thumb_path.exists():
        log("Step 6: Generating thumbnail thumb.jpg...")
        # find img/s00_0.jpg if present else first img/s00_*.jpg (sorted)
        s00_imgs = sorted(img_dir.glob("s00_*.jpg"))
        thumb_src = img_dir / "s00_0.jpg"
        if not thumb_src.exists() and s00_imgs:
            thumb_src = s00_imgs[0]
        
        if thumb_src.exists():
            im = Image.open(thumb_src).convert('RGB').resize((1280, 854))
            im = im.crop((0, 70, 1280, 790))
            im = ImageEnhance.Color(im).enhance(1.2)
            im = ImageEnhance.Contrast(im).enhance(1.08)
            d = ImageDraw.Draw(im)

            font_path = '/usr/share/fonts/truetype/sand-box/google/Anton/Anton-Regular.ttf'
            thumb_lines = extra_data.get("thumb_lines", ["YOUR DOG", "WATCH THIS"])
            line1 = thumb_lines[0] if len(thumb_lines) > 0 else "YOUR DOG"
            line2 = thumb_lines[1] if len(thumb_lines) > 1 else "WATCH THIS"

            font_size = 118
            F = ImageFont.truetype(font_path, font_size)
            while font_size > 40:
                F = ImageFont.truetype(font_path, font_size)
                w1 = d.textlength(line1, font=F)
                w2 = d.textlength(line2, font=F)
                if w1 <= 1220 and w2 <= 1220:
                    break
                font_size -= 6

            def draw_txt(t, y, fill):
                w = d.textlength(t, font=F)
                x = (1280 - w) / 2
                d.text((x, y), t, font=F, fill=fill, stroke_width=10, stroke_fill='black')

            draw_txt(line1, -10, 'white')
            draw_txt(line2, 560, (255, 221, 0))

            cx, cy, r = 660, 350, 165
            for k in range(12):
                d.ellipse((cx - r - k, cy - r - k, cx + r + k, cy + r + k), outline=(230, 20, 20))
            x0, y0, x1, y1 = 1180, 560, 850, 420
            d.line((x0, y0, x1, y1), fill=(230, 20, 20), width=26)
            a = math.atan2(y1 - y0, x1 - x0)
            L_len = 70
            p = [
                (x1 + 10 * math.cos(a), y1 + 10 * math.sin(a)),
                (x1 - L_len * math.cos(a - 0.5), y1 - L_len * math.sin(a - 0.5)),
                (x1 - L_len * math.cos(a + 0.5), y1 - L_len * math.sin(a + 0.5))
            ]
            d.polygon(p, fill=(230, 20, 20))
            im.save('thumb.jpg', quality=92)
            log("Step 6 complete: thumb.jpg generated.")
        else:
            log("Warning: No s00 image found for thumbnail generation.")
    else:
        log("Step 6 skipped (thumb.jpg exists).")

    # Step 7: meta.json
    meta_path = Path("meta.json")
    if not meta_path.exists():
        log("Step 7: Generating meta.json...")
        from render import section_windows, plan_segments
        chunks_data = json.loads(Path("chunks.json").read_text())
        texts = chunks_data["texts"]
        secof = chunks_data["secof"]
        dur = [float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f'audio/c{i:02d}.mp3'], capture_output=True, text=True).stdout or 0) for i in range(len(texts))]
        starts = []
        t = 0.0
        for d in dur:
            starts.append(t)
            t += d + 0.35
        total = t
        _, secs = section_windows(list(range(len(texts))), total)
        segs, _ = plan_segments(secs)
        used_files = [os.path.basename(s[0]) for s in segs]
        for p_item in json.loads(Path('shorts_plan.json').read_text()):
            tt = sum(dur[i] + 0.35 for i in p_item['chunks']) + 3
            _, ss = section_windows(p_item['chunks'], tt)
            sg, _ = plan_segments(ss)
            used_files += [os.path.basename(s[0]) for s in sg]

        # thumbnail file used
        s00_imgs = sorted(img_dir.glob("s00_*.jpg"))
        thumb_used_fname = 's00_0.jpg' if (img_dir / 's00_0.jpg').exists() else (s00_imgs[0].name if s00_imgs else 's00_1.jpg')
        used_files.append(thumb_used_fname)

        man = json.loads(Path('img/manifest.json').read_text())
        seen = []
        cred = []
        for f in used_files:
            if f in seen:
                continue
            seen.append(f)
            if f in man:
                cred.append(man[f]['credit'])
        Path('img/credits.txt').write_text("Photo credits:\n" + "\n".join(cred) + "\n")
        json.dump([man[f]['key'] for f in seen if f in man], Path('used_keys.json').open('w'))

        def mmss(x):
            x = int(x)
            return f"{x//60}:{x%60:02d}"

        script_data = json.loads(script_path.read_text())
        chap = []
        for si, s in enumerate(script_data['sections']):
            i0 = secof.index(si) if si in secof else 0
            chap.append(f"{mmss(starts[i0]) if si else '0:00'} {s['heading']}")

        L_credits = [l for l in Path('img/credits.txt').read_text().splitlines()[1:] if l.strip()]
        pb, us, ov = [], [], []
        for l in L_credits:
            m = re.match(r"Photo by (.+?) on Pixabay", l)
            if m:
                pb.append(m.group(1)); continue
            m = re.match(r"Photo by (.+?) on Unsplash", l)
            if m:
                us.append(m.group(1)); continue
            ov.append(l.replace("Photo by an unknown photographer", "Photo").replace(" via Openverse", ""))
        u_func = lambda x: ", ".join(dict.fromkeys(x))
        compact = ("Photo credits:\n"
                   + (f"Pixabay (Pixabay License): {u_func(pb)}\n" if pb else "")
                   + (f"Unsplash (Unsplash License): {u_func(us)}\n" if us else "")
                   + "\n".join(ov))

        tags = script_data.get("tags", ["dog behavior", "dog facts", "curious canine facts"])
        title = script_data["title"]
        desc_intro = script_data["description"]

        mu = [l.split('\t')[-1].strip() for l in Path('music_used.txt').read_text().splitlines() if l.startswith('long.mp4')] if Path('music_used.txt').exists() else []
        mname = mu[-1] if mu else ''
        CREDITS = {
            "calm-sketch-for-piano.mp3": "Music: Calm Sketch for Piano by Kevin MacLeod, CC0 via FreePD.",
            "sincere-love-ukulele.mp3": "Music: Sincere Love by Monplaisir (Relaxing Ukulele), CC0 via FreePD.",
            "time-gap-ukulele.mp3": "Music: Time Gap by Monplaisir (Relaxing Ukulele), CC0 via FreePD."
        }
        mline = CREDITS.get(mname, "")

        desc = (f"{desc_intro}\n\n"
                f"Comment {word} if your dog does this too!\n\n"
                f"Chapters:\n" + "\n".join(chap) + "\n\n"
                f"#dogbehavior #dogs #doglovers #dogfacts #curiouscaninefacts\n\n"
                + compact + ("\n" + mline if mline else ""))
        if len(desc) > 4900:
            desc = desc[:4900]

        pinned = extra_data["pinned_comment"]
        shorts_data_list = extra_data["shorts"]
        shorts_meta = []
        plan_shorts = json.loads(Path('shorts_plan.json').read_text())
        for k, s_item in enumerate(shorts_data_list):
            d_val = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f'short{k+1}.mp4'], capture_output=True, text=True).stdout or 0)
            shorts_meta.append({
                "file": os.path.abspath(f"short{k+1}.mp4"),
                "title": s_item["title"],
                "description": f"Full video: LONG_URL\n\n{s_item['blurb']}\n\n#shorts #dogs #dogbehavior #dogfacts",
                "duration_s": round(d_val, 2),
                "chunks": plan_shorts[k]['chunks'],
                "related_video": "long",
                "visibility": "public"
            })

        L_dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', 'long.mp4'], capture_output=True, text=True).stdout or 0)
        meta = {
            "long": {
                "file": os.path.abspath("long.mp4"),
                "thumb": os.path.abspath("thumb.jpg"),
                "title": title,
                "description": desc,
                "tags": tags,
                "duration_s": round(L_dur, 2),
                "voice": "en-US-AvaNeural",
                "visibility": "public",
                "language": "en",
                "playlist": "Why Dogs Do That",
                "music": mname
            },
            "comment_word": word,
            "pinned_comment": pinned,
            "chapters": chap,
            "shorts": shorts_meta
        }
        meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
        log("Step 7 complete: meta.json written.")
    else:
        log("Step 7 skipped (meta.json exists).")

    # Step 8: State updates + summary.json
    log("Step 8: Updating state and writing summary.json...")
    if work_used.exists() and not args.dry_state:
        state_used.write_text(work_used.read_text())

    titles_file = REPO / "state" / "curiouscanine" / "titles.txt"
    script_data = json.loads(script_path.read_text())
    title_text = script_data["title"]
    titles_list = [l.strip() for l in titles_file.read_text().splitlines() if l.strip()] if titles_file.exists() else []
    if title_text not in titles_list and not args.dry_state:
        titles_list.append(title_text)
        titles_file.write_text("\n".join(titles_list) + "\n")

    meta_data = json.loads(meta_path.read_text())
    long_dur = meta_data["long"]["duration_s"]
    shorts_durs = [s["duration_s"] for s in meta_data["shorts"]]
    music_used = meta_data["long"].get("music", "")
    provider_used = extra_data.get("provider", "unknown")

    summary = {
        "date": date_str,
        "title": title_text,
        "word": word,
        "provider": provider_used,
        "long_duration": long_dur,
        "shorts_durations": shorts_durs,
        "music": music_used,
        "images_rejected": locals().get('images_rejected_count', 0),
        "images_refilled": locals().get('images_refilled_count', 0),
        "fixes": fixes
    }
    summary_path = Path("summary.json")
    summary_path.write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    log("Pipeline completed successfully.")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
