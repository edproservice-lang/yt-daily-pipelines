#!/usr/bin/env python3
"""Fetch section images for Curious Canine Facts, rotating stock sources.

Sources: Pixabay (existing key), Unsplash (ACCESS_KEY in
~/.secrets/images/unsplash.txt), Pexels if a key appears later, and the
keyless Openverse API (CC0 / CC-BY photographs only; Wikimedia often
included). Missing key files are skipped quietly. Keys are never printed.
Used IDs in used_images.txt are never picked again. A manifest and credit
block are written under img/ after a successful fetch; used_images.txt is
updated later, after a render.
"""
import json, os, sys, time, requests

from media import (
    load_used, needed_images_for_text, MANIFEST_PATH, CREDITS_PATH,
)

UA = "CuriousCanineFacts/1.0 (https://www.youtube.com/@CuriousCanineFacts)"
UNSPLASH_APP = "curious_canine_facts"
# Demo Unsplash apps are capped at 50 req/hour; stay well under that per run.
UNSPLASH_REQ_BUDGET = 25
MIN_BYTES = 20000
FALLBACK_QUERY = "dog"
FALLBACK_QUERIES = [
    "dog",
    "happy dog",
    "dog portrait",
    "cute dog",
    "dog outdoors",
    "puppy",
    "dog walking",
    "golden retriever",
    "dog park",
    "dog at home",
    "friendly dog",
    "dog sleeping",
]


def _read_file(path):
    try:
        return open(os.path.expanduser(path)).read()
    except FileNotFoundError:
        return None


def _first_nonempty_line(text):
    for line in (text or "").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" not in s:
            return s
    return None


def load_plain_key(path):
    text = _read_file(path)
    if text is None:
        return None
    if "=" in text:
        # allow KEY=value files too
        for line in text.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            _, v = s.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                return v
        return None
    return text.strip() or None


def load_kv_key(path, field):
    text = _read_file(path)
    if text is None:
        return None
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        if k.strip() == field:
            return v.strip().strip('"').strip("'") or None
    return _first_nonempty_line(text)


def available_sources():
    srcs = []
    pix = load_plain_key("~/.secrets/pixabay_api_key") or load_plain_key("~/.secrets/images/pixabay.txt")
    uns = load_kv_key("~/.secrets/images/unsplash.txt", "ACCESS_KEY")
    pex = load_plain_key("~/.secrets/images/pexels.txt")
    if pix:
        srcs.append(("pixabay", pix))
    if uns:
        srcs.append(("unsplash", uns))
    if pex:
        srcs.append(("pexels", pex))
    srcs.append(("openverse", None))  # keyless
    return srcs


def _credit_line(rec):
    name = rec.get("photographer") or "an unknown photographer"
    url = rec.get("page_url") or ""
    src = rec.get("source")
    license_ = rec.get("license") or ""
    if src == "unsplash":
        return f"Photo by {name} on Unsplash" + (f" — {url}" if url else "")
    if src == "pixabay":
        return f"Photo by {name} on Pixabay" + (f" — {url}" if url else "")
    if src == "pexels":
        return f"Photo by {name} on Pexels" + (f" — {url}" if url else "")
    lic = f" ({license_})" if license_ else ""
    return f"Photo by {name} via Openverse{lic}" + (f" — {url}" if url else "")


# --------------- source search (never log URLs that may contain keys) ---------------

_unsplash_reqs = 0


def _unsplash_get(url, key, params=None):
    global _unsplash_reqs
    if _unsplash_reqs >= UNSPLASH_REQ_BUDGET:
        return None
    _unsplash_reqs += 1
    r = requests.get(
        url,
        params=params,
        headers={
            "Authorization": f"Client-ID {key}",
            "Accept-Version": "v1",
            "User-Agent": UA,
        },
        timeout=30,
    )
    if r.status_code == 403 or r.status_code == 429:
        # budget or rate limit; skip Unsplash quietly for the rest of this run
        _unsplash_reqs = UNSPLASH_REQ_BUDGET
        return None
    if r.status_code != 200:
        return None
    return r


def search_pixabay(query, key, used, pages=1):
    out = []
    for page in range(1, pages + 1):
        try:
            r = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": key,
                    "q": query,
                    "image_type": "photo",
                    "orientation": "horizontal",
                    "min_width": 1280,
                    "per_page": 30,
                    "page": page,
                    "safesearch": "true",
                },
                headers={"User-Agent": UA},
                timeout=30,
            )
            if r.status_code != 200:
                break
            hits = r.json().get("hits") or []
        except Exception:
            break
        if not hits:
            break
        for h in hits:
            kid = f"pixabay:{h['id']}"
            if kid in used:
                continue
            url = h.get("largeImageURL") or h.get("webformatURL")
            if not url:
                continue
            out.append({
                "key": kid,
                "source": "pixabay",
                "id": str(h["id"]),
                "url": url,
                "photographer": h.get("user") or "",
                "page_url": h.get("pageURL") or "",
                "license": "Pixabay License",
            })
        if len(hits) < 30:
            break
    return out


def search_unsplash(query, key, used, pages=1):
    out = []
    for page in range(1, pages + 1):
        r = _unsplash_get(
            "https://api.unsplash.com/search/photos",
            key,
            params={
                "query": query,
                "orientation": "landscape",
                "per_page": 20,
                "page": page,
                "content_filter": "high",
            },
        )
        if r is None:
            break
        try:
            results = r.json().get("results") or []
        except Exception:
            break
        for h in results:
            hid = h.get("id")
            if not hid:
                continue
            kid = f"unsplash:{hid}"
            if kid in used:
                continue
            user = h.get("user") or {}
            username = user.get("username") or ""
            name = user.get("name") or username or "an Unsplash photographer"
            page_url = ""
            if username:
                page_url = (
                    f"https://unsplash.com/@{username}"
                    f"?utm_source={UNSPLASH_APP}&utm_medium=referral"
                )
            download_location = (h.get("links") or {}).get("download_location")
            raw = (h.get("urls") or {}).get("raw") or (h.get("urls") or {}).get("full")
            out.append({
                "key": kid,
                "source": "unsplash",
                "id": str(hid),
                "url": raw,
                "download_location": download_location,
                "photographer": name,
                "page_url": page_url,
                "license": "Unsplash License",
                "_unsplash_key": True,  # flag only; the actual key is not stored
            })
        if len(results) < 20:
            break
    return out


def search_pexels(query, key, used, pages=1):
    out = []
    for page in range(1, pages + 1):
        try:
            r = requests.get(
                "https://api.pexels.com/v1/search",
                params={
                    "query": query,
                    "orientation": "landscape",
                    "per_page": 30,
                    "page": page,
                },
                headers={"Authorization": key, "User-Agent": UA},
                timeout=30,
            )
            if r.status_code != 200:
                break
            photos = r.json().get("photos") or []
        except Exception:
            break
        for h in photos:
            kid = f"pexels:{h['id']}"
            if kid in used:
                continue
            src = h.get("src") or {}
            url = src.get("large2x") or src.get("original") or src.get("large")
            if not url:
                continue
            out.append({
                "key": kid,
                "source": "pexels",
                "id": str(h["id"]),
                "url": url,
                "photographer": (h.get("photographer") or ""),
                "page_url": h.get("photographer_url") or h.get("url") or "",
                "license": "Pexels License",
            })
        if len(photos) < 30:
            break
    return out


_ALLOWED_OPENVERSE = {"cc0", "pdm", "cc0-1.0", "pdm-1.0", "by", "by-4.0", "by-3.0", "by-2.0", "cc-by", "cc-by-4.0"}


def _openverse_ok(license_field):
    s = (license_field or "").strip().lower().replace("_", "-").replace(" ", "")
    s = s.replace("cc-by", "by").replace("creativecommons", "")
    return s in _ALLOWED_OPENVERSE or s.startswith("cc0") or s in {"by", "by-4.0", "by-3.0"} or s.startswith("pdm")


def search_openverse(query, _key, used, pages=1):
    out = []
    for page in range(1, pages + 1):
        try:
            r = requests.get(
                "https://api.openverse.org/v1/images/",
                params={
                    "q": query,
                    "license": "cc0,pdm,by",
                    "category": "photograph",
                    "page_size": 20,
                    "page": page,
                    "mature": "false",
                },
                headers={"User-Agent": UA, "Accept": "application/json"},
                timeout=30,
            )
            if r.status_code != 200:
                break
            results = r.json().get("results") or []
        except Exception:
            break
        for h in results:
            lic = h.get("license") or ""
            if not _openverse_ok(lic):
                continue
            hid = h.get("id")
            if not hid:
                continue
            kid = f"openverse:{hid}"
            if kid in used:
                continue
            url = h.get("url")
            if not url:
                continue
            ver = h.get("license_version") or ""
            license_name = f"CC {lic.upper()} {ver}".strip()
            if lic.lower() in {"cc0", "pdm", "cc0-1.0", "pdm-1.0"}:
                license_name = "CC0" if "cc0" in lic.lower() else "Public Domain"
            out.append({
                "key": kid,
                "source": "openverse",
                "id": str(hid),
                "url": url,
                "photographer": h.get("creator") or "an unknown photographer",
                "page_url": h.get("foreign_landing_url") or h.get("license_url") or "",
                "license": license_name,
            })
        if len(results) < 20:
            break
    return out


SEARCHERS = {
    "pixabay": search_pixabay,
    "unsplash": search_unsplash,
    "pexels": search_pexels,
    "openverse": search_openverse,
}


def rotate_pick(pools, names, n, start=0, used=None):
    """Take up to n items, cycling sources. `pools` is name -> list of candidates."""
    used = used if used is not None else set()
    picked = []
    if not names:
        return picked
    i = 0
    while len(picked) < n:
        got = False
        for k in range(len(names)):
            src = names[(start + i + k) % len(names)]
            bucket = pools.get(src) or []
            while bucket:
                cand = bucket.pop(0)
                if cand["key"] in used:
                    continue
                picked.append(cand)
                used.add(cand["key"])
                got = True
                break
            if got:
                break
        if not got:
            break
        i += 1
    return picked


def resolve_download_url(item, source_keys):
    """For Unsplash, hit download_location (required) and return the file URL."""
    if item.get("source") != "unsplash":
        return item.get("url")
    loc = item.get("download_location")
    key = source_keys.get("unsplash")
    if not loc or not key:
        return item.get("url")
    r = _unsplash_get(loc, key)
    if r is None:
        return item.get("url")
    try:
        return (r.json() or {}).get("url") or item.get("url")
    except Exception:
        return item.get("url")


def download(url, dest, retries=4):
    if not url:
        return False
    for attempt in range(retries):
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=40, stream=True)
            if r.status_code != 200:
                time.sleep(1 + attempt)
                continue
            data = r.content
            if len(data) < MIN_BYTES:
                time.sleep(1 + attempt)
                continue
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            open(dest, "wb").write(data)
            return True
        except Exception:
            time.sleep(1 + attempt)
    return False


def write_credits(manifest, path=CREDITS_PATH):
    lines = ["Photo credits:"]
    seen = set()
    for rec in manifest.values():
        if not isinstance(rec, dict):
            continue
        line = rec.get("credit") or _credit_line(rec)
        if line and line not in seen:
            seen.add(line)
            lines.append(line)
    # Required Unsplash landing-page credit when any Unsplash photo is used.
    if any(isinstance(r, dict) and r.get("source") == "unsplash" for r in manifest.values()):
        lines.append(
            f"Photos from Unsplash: https://unsplash.com/?utm_source={UNSPLASH_APP}&utm_medium=referral"
        )
    text = "\n".join(lines) + "\n"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    open(path, "w").write(text)
    return text


def refill_section_candidates(query, used_keys, sources=None, extra_queries=None):
    """Yield fresh candidate photo dicts across all available sources and fallback queries."""
    if sources is None:
        sources = available_sources()
    seen = set(used_keys)
    queries = []
    for q in ([query] + list(extra_queries or []) + FALLBACK_QUERIES):
        q = (q or "").strip()
        if q and q.lower() not in {x.lower() for x in queries}:
            queries.append(q)

    # Round 1: specific query across all sources (deeper pages for pixabay/openverse)
    # Round 2+: broad dog fallback queries (skip unsplash after first fallback to save demo quota)
    for qi, q in enumerate(queries):
        for src, key in sources:
            if src == "unsplash" and qi > 1:
                continue
            pages = 5 if src == "pixabay" else (4 if src == "openverse" else (3 if src == "pexels" else 1))
            fn = SEARCHERS[src]
            items = fn(q, key, seen, pages=pages)
            for item in items:
                k = item.get("key")
                if not k or k in seen:
                    continue
                seen.add(k)
                yield item


def fetch_sections(sections, dest="img", dry_run=False, needs=None):
    sources = available_sources()
    names = [s[0] for s in sources]
    keys = {s[0]: s[1] for s in sources}
    used = load_used()
    in_run = set()
    cache = {}  # (source, query) -> candidate list
    planned = []
    manifest = {}
    downloaded = 0

    def pool_for(src, query, pages=None):
        ck = (src, query)
        if ck not in cache:
            if dry_run:
                cache[ck] = []
            else:
                fn = SEARCHERS[src]
                if pages is None:
                    pages = 3 if src == "pixabay" else (3 if src == "openverse" else (2 if src == "pexels" else 1))
                cache[ck] = fn(query, keys.get(src), used | in_run, pages=pages)
        return cache[ck]

    for i, sec in enumerate(sections):
        query = (sec.get("query") or FALLBACK_QUERY).strip() or FALLBACK_QUERY
        if needs is not None and i < len(needs) and needs[i]:
            need = max(2, int(needs[i]))
        else:
            need = needed_images_for_text(sec.get("text") or "")
        if dry_run:
            srcs = [names[(i + k) % len(names)] for k in range(need)] if names else []
            planned.append((i, query, need, srcs, [f"{s}:dry" for s in srcs]))
            continue
        # Pick extra candidates so download failures don't leave a section short.
        pick_target = need + 3
        pools = {src: pool_for(src, query) for src in names}
        picked = rotate_pick(pools, names, pick_target, start=i, used=in_run | used)
        if len(picked) < pick_target:
            # Rotate through broad dog fallback queries, keeping Unsplash call volume low.
            fb_names = [s for s in names if s != "unsplash"] or names
            for fb_q in FALLBACK_QUERIES:
                if len(picked) >= pick_target:
                    break
                fb_pools = {src: pool_for(src, fb_q) for src in fb_names}
                more = rotate_pick(
                    fb_pools,
                    fb_names,
                    pick_target - len(picked),
                    start=i + len(picked),
                    used=in_run | used | {p["key"] for p in picked},
                )
                picked.extend(more)
        planned.append((i, query, need, [p["source"] for p in picked[:need]], [p["key"] for p in picked[:need]]))
        got = 0
        for item in picked:
            fname = f"s{i:02d}_{got}.jpg"
            path = os.path.join(dest, fname)
            url = resolve_download_url(item, keys)
            # do not keep the unsplash flag or any key material in the manifest
            rec = {k: v for k, v in item.items() if k not in {"url", "download_location", "_unsplash_key"}}
            rec["credit"] = _credit_line(rec)
            if download(url, path):
                manifest[fname] = rec
                in_run.add(item["key"])
                got += 1
                downloaded += 1
            if got >= need:
                break
        planned[-1] = (
            i,
            query,
            need,
            [manifest[f"s{i:02d}_{m}.jpg"]["source"] for m in range(got)],
            [manifest[f"s{i:02d}_{m}.jpg"]["key"] for m in range(got)],
        )

    if not dry_run:
        os.makedirs(dest, exist_ok=True)
        open(MANIFEST_PATH, "w").write(json.dumps(manifest, indent=1))
        write_credits(manifest)
    return {"sources": names, "planned": planned, "downloaded": downloaded, "manifest": manifest}

def _print_plan(result):
    print("sources available:", ", ".join(result["sources"]))
    skipped = []
    if "pexels" not in result["sources"]:
        skipped.append("pexels")
    if "unsplash" not in result["sources"]:
        skipped.append("unsplash")
    if "pixabay" not in result["sources"]:
        skipped.append("pixabay")
    if skipped:
        print("sources skipped (no key):", ", ".join(skipped))
    for i, query, need, srcs, keys in result["planned"]:
        print(f"  s{i:02d} query={query!r} need={need} got={len(srcs)} rotate={','.join(srcs) or '-'}")
    print("downloaded:", result["downloaded"], "unsplash_api_calls:", result["unsplash_reqs"])


def self_test():
    # rotation and used-list, no network
    used = {"pixabay:1", "openverse:x"}
    pools = {
        "pixabay": [
            {"key": "pixabay:1", "source": "pixabay"},
            {"key": "pixabay:2", "source": "pixabay"},
            {"key": "pixabay:3", "source": "pixabay"},
        ],
        "unsplash": [
            {"key": "unsplash:a", "source": "unsplash"},
            {"key": "unsplash:b", "source": "unsplash"},
        ],
        "openverse": [
            {"key": "openverse:x", "source": "openverse"},
            {"key": "openverse:y", "source": "openverse"},
            {"key": "openverse:z", "source": "openverse"},
        ],
    }
    names = ["pixabay", "unsplash", "openverse"]
    # copy pools because rotate_pick pops
    import copy
    picked = rotate_pick(copy.deepcopy(pools), names, 6, start=0, used=set(used))
    keys = [p["key"] for p in picked]
    srcs = [p["source"] for p in picked]
    assert "pixabay:1" not in keys and "openverse:x" not in keys, keys
    # start=0 prefers pixabay first, then unsplash, openverse, ...
    assert srcs[0] == "pixabay" and srcs[1] == "unsplash" and srcs[2] == "openverse", srcs
    assert len(keys) == 6, keys
    assert len(set(keys)) == 6, keys
    # missing pexels is simply not in names
    assert "pexels" not in names
    n = needed_images_for_text(" ".join(["word"] * 86))
    assert n >= 8, n  # ~32s / 3.5s + spare
    print("self-test ok: rotation, used-skip, no pexels, fetch estimate", n, "keys", keys)
    return True


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--self-test" in args:
        self_test()
        raise SystemExit(0)
    dry = "--dry-run" in args
    dest = "img"
    if "--dest" in args:
        dest = args[args.index("--dest") + 1]
    script = json.load(open("script.json"))
    result = fetch_sections(script["sections"], dest=dest, dry_run=dry)
    _print_plan(result)
    print("ok" if dry or result["downloaded"] else "warning: no images downloaded")
