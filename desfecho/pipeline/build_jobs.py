#!/usr/bin/env python3
"""episode.json -> images/jobs.json for sd_images.py. Usage: build_jobs.py OUTDIR"""
import json, re, sys
from pathlib import Path
out = Path(sys.argv[1]); ep = json.loads((out/"episode.json").read_text())
sbp = out/"storyboard.json"
if sbp.exists():  # storyboard anchored to narration sentences
    sb = json.loads(sbp.read_text()); ep["characters"] = sb["characters"]; ep["scenes"] = sb["scenes"]
chars = {c["id"]: c for c in ep["characters"]}
STYLE = "cinematic film still, photorealistic, "
TAIL = ", cinematic lighting, 35mm film, shallow depth of field"
def short(c):
    parts = [x.strip() for x in c["look"].rstrip(".").split(",")]
    return f"{parts[0]} in {parts[-1]}" if len(parts) > 1 else parts[0]
def build(shot, ids):
    """prompt (CLIP-L): style + shot with names -> short character tag; prompt_2 (OpenCLIP-G): full looks + style."""
    s = shot; found = []
    for cid, c in chars.items():
        first = c["name"].split()[0]
        if re.search(rf"\b{re.escape(first)}\b", s) or cid in ids:
            found.append(cid)
        s = re.sub(rf"\b{re.escape(c['name'])}\b|\b{re.escape(first)}\b", f"the {short(c)}", s, count=1)
        s = re.sub(rf"\b{re.escape(c['name'])}\b|\b{re.escape(first)}\b", "them", s)
    p1 = STYLE + s.rstrip(".")
    looks = "; ".join(chars[c]["look"].rstrip(".") for c in found)
    p2 = s.rstrip(".") + (", " + looks if looks else "") + TAIL  # OpenCLIP-G: scene first so the action is respected
    return p1, p2
def _old_build(shot, ids):
    s = shot
    used = set()
    for cid, c in chars.items():
        first = c["name"].split()[0]
        if re.search(rf"\b{re.escape(first)}\b", s):
            s = re.sub(rf"\b{re.escape(c['name'])}\b|\b{re.escape(first)}\b", f"({c['look'].rstrip('.')})", s, count=1)
            s = re.sub(rf"\b{re.escape(c['name'])}\b|\b{re.escape(first)}\b", "them", s)
            used.add(cid)
    extra = [chars[i]["look"].rstrip(".") for i in ids if i in chars and i not in used]
    if extra: s = s.rstrip(".") + ", featuring " + "; ".join(extra)
    return STYLE + s.rstrip(".") + TAIL
jobs = []
for i, sc in enumerate(ep["scenes"], 1):
    p1, p2 = build(sc["shot"], sc.get("chars", [])); jobs.append({"prompt": p1, "prompt_2": p2, "seed": 7000 + i * 31, "out": str(out/"images"/f"{i:02d}.png"), "from": sc.get("from")})
ids = [c for c in chars][:2]
p1, p2 = build(ep.get("thumbnail_shot", ep["scenes"][len(ep["scenes"])//2]["shot"]), ids)
jobs.insert(0, {"prompt": p1, "prompt_2": p2, "seed": 999, "out": str(out/"images"/"thumb_src.png")})
(out/"images").mkdir(exist_ok=True)
(out/"images"/"jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=1))
print(len(jobs), "jobs;", jobs[0]["prompt"], "||", jobs[0]["prompt_2"]); print(jobs[3]["prompt"], "||", jobs[3]["prompt_2"])
