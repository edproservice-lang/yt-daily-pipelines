"""Shared helpers for Curious Canine Facts image timing and used-image tracking."""
import json, math, os

USED_PATH = "used_images.txt"
MANIFEST_PATH = "img/manifest.json"
CREDITS_PATH = "img/credits.txt"
MAX_IMAGE_SEC = 5.0
MIN_PREF_SEC = 3.5
TARGET_SEC = 4.25
# Slightly conservative so we over-fetch rather than run short at render time.
ESTIMATE_WPM = 165.0


def image_count(duration, available=None):
    """How many images to cover `duration` seconds, each on screen at most 5.0s.

    Prefers about 3.5–5.0s per image. If duration itself is over 5s, never
    returns a count that would hold one still longer than MAX_IMAGE_SEC.
    Returns None if `available` is set and is below the minimum required.
    """
    duration = float(duration)
    if duration <= 0:
        n_min, n = 1, 1
    else:
        n_min = max(1, math.ceil(duration / MAX_IMAGE_SEC - 1e-9))
        if duration < MIN_PREF_SEC:
            n_max = n_min
        else:
            n_max = max(n_min, math.floor(duration / MIN_PREF_SEC + 1e-9))
        n_ideal = max(n_min, int(round(duration / TARGET_SEC) or 1))
        n = min(max(n_ideal, n_min), n_max)
    if available is not None:
        if available < n_min:
            return None
        n = min(n, available)
    return n


def needed_images_for_text(text, extra_gap=1.2):
    """How many photos to fetch for a narration section, with a spare."""
    words = max(1, len((text or "").split()))
    dur = words / ESTIMATE_WPM * 60.0 + extra_gap
    return max(2, math.ceil(dur / MIN_PREF_SEC) + 1)


def load_used(path=USED_PATH):
    used = set()
    if not os.path.exists(path):
        return used
    for line in open(path):
        line = line.strip()
        if line and not line.startswith("#"):
            used.add(line)
    return used


def append_used(keys, path=USED_PATH):
    used = load_used(path)
    new = []
    for key in keys:
        if key and key not in used:
            new.append(key)
            used.add(key)
    if not new:
        return 0
    exists = os.path.exists(path)
    with open(path, "a") as f:
        if exists and os.path.getsize(path) and not open(path, "rb").read().endswith(b"\n"):
            f.write("\n")
        for key in new:
            f.write(key + "\n")
    return len(new)


def load_manifest(path=MANIFEST_PATH):
    if not os.path.exists(path):
        return {}
    return json.load(open(path))


def manifest_keys(man=None):
    man = load_manifest() if man is None else man
    keys = []
    for rec in man.values():
        key = rec.get("key") if isinstance(rec, dict) else rec
        if key:
            keys.append(key)
    return keys


def append_manifest_to_used():
    return append_used(manifest_keys())
