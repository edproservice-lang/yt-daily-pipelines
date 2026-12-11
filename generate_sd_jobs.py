#!/usr/bin/env python3
"""Generate jobs.json from curiouscanine script.json for Kaggle SD generation."""
import json, random, os
from pathlib import Path

REPO = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve().parent.parent
work_dir = Path(os.environ.get("WORK_DIR", ".")).resolve()
# Resolve workdir: GitHub sets WORK as GITHUB_WORKSPACE/work/curiouscanine/DATE
# We need to find script.json relative to REPO
script_path = REPO / "curiouscanine" / "script.json"

if not script_path.exists():
    raise SystemExit(f"script.json not found at {script_path}")

script = json.load(open(script_path))
jobs = []
for i, sec in enumerate(script["sections"]):
    seed = random.randint(0, 2**31 - 1)
    out_name = f"img/s{i:02d}_{seed:03d}.jpg"
    jobs.append({"prompt": sec["query"], "seed": seed, "out": out_name})

jobs_path = Path("jobs.json")
jobs_path.write_text(json.dumps(jobs, indent=1))
print(f"Generated {len(jobs)} jobs for SD image generation to {jobs_path}")