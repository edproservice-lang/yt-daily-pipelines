#!/usr/bin/env python3
# Curious Canine can upload with --channel curiouscanine once ~/.secrets/curiouscanine-youtube-token.json exists; the daily canine routine is not switched yet.
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_FORCED_PRIVATE = 3

TEMPLATES = {
    "desfecho": {
        "long": (13, 0, 0),
        "shorts": [
            (18, 30, 0),
            (11, 30, 1),
        ]
    },
    "curiouscanine": {
        "long": (14, 30, 0),
        "shorts": [
            (17, 30, 0),
            (21, 0, 0),
            (0, 30, 1),
            (10, 0, 1),
            (13, 15, 1),
        ]
    }
}

def get_credentials(token_path=None, channel=None):
    if not token_path:
        token_path = os.environ.get("YOUTUBE_TOKEN_PATH")
    if not token_path and channel:
        if channel == "curiouscanine":
            token_path = os.path.expanduser("~/.secrets/curiouscanine-youtube-token.json")
        else:
            token_path = os.path.expanduser("~/.secrets/desfecho-youtube-token.json")
    if not token_path:
        token_path = os.path.expanduser("~/.secrets/desfecho-youtube-token.json")
    else:
        token_path = os.path.expanduser(token_path)

    if not os.path.exists(token_path):
        raise FileNotFoundError(f"Token file not found at {token_path}")
    creds = Credentials.from_authorized_user_file(token_path)
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(creds.to_json())
        except Exception as e:
            print(f"Error refreshing token: {e}", file=sys.stderr)
            raise
    return creds


def is_desfecho_channel(channel):
    """True for Desfecho, including the default when --channel is omitted."""
    return channel != "curiouscanine"

def contains_synthetic_media_for(channel):
    """Both channels publish AI-made content, so every upload (long + Shorts,
    Desfecho and Curious Canine) discloses altered/synthetic media via
    status.containsSyntheticMedia on videos.insert."""
    return True

def ensure_full_video_link(description, full_url, lead_in):
    """Guarantee the full-video link is in a Short description.

    The Shorts 'related video' chip shown in the player can only be set in
    YouTube Studio/the app; the Data API exposes no field for it. The link
    therefore has to travel in the description (and in a channel comment,
    see post_link_comment) on every Short, whatever the meta contains.
    """
    desc = (description or "").replace("{LONG_URL}", full_url).replace("LONG_URL", full_url)
    if full_url not in desc:
        desc = f"{lead_in.format(url=full_url)}\n\n{desc}".strip()
    return desc

def link_comment_text(lang, full_url):
    if lang and lang.startswith("en"):
        return f"▶️ Watch the full video here: {full_url}"
    return f"▶️ Assista ao vídeo completo aqui: {full_url}"

# Automatic link comments are paused for Desfecho Shorts for ten days.
# They resume automatically on 2027-01-08 at 00:00 BRT.
DESFECHO_COMMENTS_RESUME = datetime(2027, 1, 8, 0, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))

def desfecho_link_comments_paused(channel, now=None):
    if not is_desfecho_channel(channel):
        return False
    now = now or datetime.now(ZoneInfo("America/Sao_Paulo"))
    return now < DESFECHO_COMMENTS_RESUME

def post_link_comment(yt, video_id, text, channel=None):
    """Post the channel comment carrying the full-video link on a Short.
    Returns the comment thread id, or None if the API refused (e.g. the
    Short is still private/scheduled); callers then mark it pending."""
    if channel is not None and desfecho_link_comments_paused(channel):
        return None
    try:
        res = yt.commentThreads().insert(
            part="snippet",
            body={"snippet": {"videoId": video_id,
                              "topLevelComment": {"snippet": {"textOriginal": text}}}},
        ).execute()
        return res.get("id")
    except Exception as e:
        print(f"Warning: link comment on {video_id} not posted yet: {e}", file=sys.stderr)
        return None

def post_pending_link_comments(yt, channel, lang, max_posts=10):
    """Catch-up for Shorts uploaded in previous runs whose link comment is
    still pending (they were scheduled/private at upload time), plus recent
    Shorts from before link comments existed. Scans the committed
    state/<channel>/<date>/uploads.json files (last 3 date dirs); the
    workflow's 'git add state' commits the updated records."""
    ch = "curiouscanine" if channel == "curiouscanine" else "desfecho"
    if desfecho_link_comments_paused(ch):
        print("Desfecho Shorts link comments paused until 2027-01-08 00:00 BRT.", flush=True)
        return 0
    state_root = Path.cwd() / "state" / ch
    if not state_root.is_dir():
        return 0
    posted = 0
    now = datetime.now(ZoneInfo("UTC"))
    date_dirs = sorted([d for d in state_root.iterdir() if d.is_dir()], reverse=True)[:3]
    for date_dir in date_dirs:
        uploads_path = date_dir / "uploads.json"
        if not uploads_path.exists():
            continue
        try:
            data = json.loads(uploads_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        full_url = (data.get("full") or {}).get("url")
        if not full_url:
            continue
        changed = False
        for entry in (data.get("shorts") or {}).values():
            if posted >= max_posts:
                break
            if not isinstance(entry, dict) or not entry.get("id") or entry.get("link_comment"):
                continue
            publish_at = entry.get("publishAt") or entry.get("publish_at")
            if publish_at:
                try:
                    if datetime.fromisoformat(str(publish_at).replace("Z", "+00:00")) > now:
                        continue
                except ValueError:
                    pass
            try:
                items = yt.videos().list(part="status", id=entry["id"]).execute().get("items", [])
                if not items or items[0].get("status", {}).get("privacyStatus") != "public":
                    continue
            except Exception as e:
                print(f"Warning: could not check {entry['id']} for link comment: {e}", file=sys.stderr)
                continue
            thread_id = post_link_comment(yt, entry["id"], link_comment_text(lang, entry.get("full_url") or full_url), channel=ch)
            if thread_id:
                entry["link_comment"] = {"id": thread_id}
                entry.pop("link_comment_pending", None)
                changed = True
                posted += 1
                print(f"Link comment posted on Short {entry['id']}: {thread_id}", flush=True)
        if changed:
            uploads_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return posted

def parse_tags(tags):
    if isinstance(tags, str):
        return [t.strip() for t in tags.split(",") if t.strip()]
    elif isinstance(tags, list):
        return [str(t).strip() for t in tags if str(t).strip()]
    return []

def ensure_shorts(text, is_title=True):
    if not text:
        text = "Shorts" if is_title else "#Shorts"
    if "#shorts" not in text.lower():
        text = text.strip() + " #shorts"
    return text

def _avoid_quiet_hours(dt, channel):
    """Push any overnight candidate out of quiet hours (America/Sao_Paulo).
    - desfecho (pt-BR): no Shorts between 00:00 and 07:29 BRT -> bump to 07:30 BRT.
    - curiouscanine (en-US): no Shorts between 01:00 and 08:29 BRT -> bump to 08:30 BRT.
    """
    if channel == "curiouscanine":
        if (1 <= dt.hour < 8) or (dt.hour == 8 and dt.minute < 30):
            return dt.replace(hour=8, minute=30, second=0, microsecond=0)
    else:
        if dt.hour < 7 or (dt.hour == 7 and dt.minute < 30):
            return dt.replace(hour=7, minute=30, second=0, microsecond=0)
    return dt


DESFECHO_SHORTS_RESUME = datetime(2026, 12, 31, 12, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))

def parse_publish_dt(value):
    if not value:
        return None
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    tz = ZoneInfo("America/Sao_Paulo")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(tz)

def local_desfecho_short_times():
    """Publication times recorded for previously uploaded Desfecho Shorts."""
    roots = [Path.cwd() / "state" / "desfecho", Path(__file__).resolve().parents[2] / "state" / "desfecho"]
    times = []
    seen = set()
    for root in roots:
        if not root.is_dir():
            continue
        for f in sorted(root.glob("*/uploads.json"))[-10:]:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for entry in (data.get("shorts") or {}).values():
                if not isinstance(entry, dict):
                    continue
                vid = entry.get("id")
                if vid and vid in seen:
                    continue
                dt = parse_publish_dt(entry.get("publishAt") or entry.get("publish_at"))
                if dt:
                    times.append(dt)
                    if vid:
                        seen.add(vid)
    return times

def channel_desfecho_short_times(yt):
    """Read actual channel schedule, including Shorts uploaded by earlier runs."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute().get("items", [])
    if not ch:
        return []
    playlist = ch[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=playlist, maxResults=50).execute().get("items", [])
    ids = [x["contentDetails"]["videoId"] for x in items]
    if not ids:
        return []
    videos = yt.videos().list(part="snippet,status,contentDetails", id=",".join(ids)).execute().get("items", [])
    times = []
    for v in videos:
        sn, st = v.get("snippet", {}), v.get("status", {})
        if "#shorts" not in sn.get("title", "").lower():
            continue
        if st.get("publishAt"):
            dt = parse_publish_dt(st["publishAt"])
        elif st.get("privacyStatus") == "public":
            dt = parse_publish_dt(sn.get("publishedAt"))
        else:
            dt = None
        if dt:
            times.append(dt)
    return times

def plan_desfecho_shorts(now, occupied=None, count=2, previous=None):
    """Use only 18:30 and 11:30 BRT slots. A late run goes to the next free slot."""
    tz = ZoneInfo("America/Sao_Paulo")
    occupied = [parse_publish_dt(x) for x in (occupied or [])]
    occupied = [x for x in occupied if x is not None]
    earliest = max(now + timedelta(days=0, minutes=10), DESFECHO_SHORTS_RESUME)
    if previous is None:
        # Normal start: this evening at 18:30. If that slot has passed,
        # use the next available slot (11:30 the following day).
        evening = datetime(now.year, now.month, now.day, 18, 30, tzinfo=tz)
        if evening >= now + timedelta(minutes=10):
            earliest = max(earliest, evening)
    else:
        earliest = max(earliest, previous + timedelta(hours=6))

    result = []
    day = earliest.date()
    while len(result) < count:
        for hour, minute in ((11, 30), (18, 30)):
            cand = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
            if _avoid_quiet_hours(cand, "desfecho") != cand:
                continue
            if cand < earliest:
                continue
            if any(abs(cand - other) < timedelta(hours=6) for other in occupied):
                continue
            result.append({
                "index": len(result) + 1,
                "template_slot": cand.isoformat(),
                "publish_dt": cand.isoformat(),
                "publish_at": cand.isoformat(),
            })
            occupied.append(cand)
            earliest = cand + timedelta(hours=6)
            if len(result) == count:
                break
        day += timedelta(days=1)
    return result

def plan_publish_times(channel, now=None, n_shorts=5, occupied=None):
    tz = ZoneInfo("America/Sao_Paulo")
    if now is None:
        now = datetime.now(tz)
    elif isinstance(now, str):
        now = datetime.fromisoformat(now)
        if now.tzinfo is None:
            now = now.replace(tzinfo=tz)
        else:
            now = now.astimezone(tz)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=tz)
    else:
        now = now.astimezone(tz)

    ch = "curiouscanine" if channel == "curiouscanine" else "desfecho"
    tpl = TEMPLATES[ch]
    d = now.date()
    lead = timedelta(minutes=10)

    lh, lm, ld = tpl["long"]
    long_slot = datetime(d.year, d.month, d.day, lh, lm, tzinfo=tz) + timedelta(days=ld)

    long_scheduled = False
    long_publish_dt = None

    if long_slot >= now + lead:
        long_scheduled = True
        long_publish_dt = long_slot
    else:
        long_scheduled = False
        long_publish_dt = now

    shorts_plan = []
    prev_dt = None

    if ch == "desfecho":
        shorts_plan = plan_desfecho_shorts(now, occupied=occupied, count=min(max(n_shorts, 0), 2))

    for idx, (sh, sm, sd) in enumerate([] if ch == "desfecho" else tpl["shorts"][:n_shorts], 1):
        slot_date = d + timedelta(days=sd)
        slot_dt = datetime(slot_date.year, slot_date.month, slot_date.day, sh, sm, tzinfo=tz)

        min_dt = now + lead
        if prev_dt is not None:
            min_dt = max(min_dt, prev_dt + timedelta(hours=3))

        cand = _avoid_quiet_hours(max(slot_dt, min_dt), ch)

        long_actual_dt = long_slot if long_scheduled else now
        if abs(cand - long_actual_dt) < timedelta(minutes=15):
            if cand >= long_actual_dt:
                cand = max(cand, long_actual_dt + timedelta(minutes=15))
            else:
                cand = min(cand, long_actual_dt - timedelta(minutes=15))
                cand = max(cand, min_dt)
            cand = _avoid_quiet_hours(cand, ch)

        shorts_plan.append({
            "index": idx,
            "template_slot": slot_dt.isoformat(),
            "publish_dt": cand.isoformat(),
            "publish_at": cand.isoformat()
        })
        prev_dt = cand

    return {
        "channel": ch,
        "now": now.isoformat(),
        "long": {
            "scheduled": long_scheduled,
            "publish_dt": long_publish_dt.isoformat() if long_scheduled and long_publish_dt else None,
            "publish_at": long_publish_dt.isoformat() if long_scheduled and long_publish_dt else None,
            "immediate": not long_scheduled
        },
        "shorts": shorts_plan
    }

def resolve_path(outdir, path_str):
    if not path_str:
        return None
    p = Path(path_str)
    if p.is_absolute():
        return p
    p_out = outdir / path_str
    if p_out.exists():
        return p_out
    return p

def upload_video(yt, file, title, description, tags, category_id="24", privacy="public", thumbnail=None, lang="pt-BR", contains_synthetic_media=True, publish_at=None):
    tags_list = parse_tags(tags)
    title = title[:100]
    description = description[:4900]
    
    status = {
        "privacyStatus": "private" if publish_at else privacy,
        "selfDeclaredMadeForKids": False,
        "embeddable": True
    }
    if publish_at:
        status["publishAt"] = publish_at
    if contains_synthetic_media:
        status["containsSyntheticMedia"] = True
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags_list,
            "categoryId": category_id,
            "defaultLanguage": lang,
            "defaultAudioLanguage": lang
        },
        "status": status
    }
    
    media_file_upload = MediaFileUpload(file, chunksize=8*1024*1024, resumable=True, mimetype="video/mp4")
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media_file_upload)
    
    response = None
    retries = 0
    while response is None:
        try:
            status_chunk, response = request.next_chunk()
            if status_chunk:
                print(f"Upload progress: {int(status_chunk.progress() * 100)}%", flush=True)
        except (HttpError, ConnectionError, OSError) as e:
            status_code = getattr(e, 'resp', None) and getattr(e.resp, 'status', None)
            if isinstance(e, HttpError) and status_code not in (500, 502, 503, 504):
                raise
            retries += 1
            if retries > 8:
                raise
            sleep_time = 2 ** retries
            print(f"Upload error {e}, retrying in {sleep_time}s (attempt {retries}/8)...", flush=True)
            time.sleep(sleep_time)
            continue
        except Exception:
            raise
            
    vid = response.get("id")
    
    if thumbnail and Path(thumbnail).exists():
        try:
            yt.thumbnails().set(
                videoId=vid,
                media_body=MediaFileUpload(thumbnail, mimetype="image/jpeg")
            ).execute()
        except HttpError as e:
            print(f"Warning: Failed to set thumbnail for {vid}: {e}", file=sys.stderr)
            
    try:
        res = yt.videos().list(part="status", id=vid).execute()
        items = res.get("items", [])
        st = items[0]["status"] if items else {}
        actual = st.get("privacyStatus", "private" if publish_at else privacy)
        actual_publish_at = st.get("publishAt")
    except Exception:
        actual = "private" if publish_at else privacy
        actual_publish_at = publish_at
        
    forced_private = (not publish_at and privacy == "public" and actual == "private")
    if forced_private:
        print(f"FORCED_PRIVATE: YouTube set video {vid} to private (unaudited API project); flip to public in Studio", flush=True)
        
    result = {
        "containsSyntheticMedia": bool(contains_synthetic_media),
        "id": vid,
        "url": f"https://youtu.be/{vid}",
        "requested": privacy,
        "privacy": actual,
        "forced_private": forced_private
    }
    if publish_at:
        result["publishAt"] = actual_publish_at or publish_at
        result["publish_at"] = actual_publish_at or publish_at
    return result

def cmd_video(args):
    creds = get_credentials(token_path=args.token, channel=args.channel)
    yt = build("youtube", "v3", credentials=creds)

    
    title = args.title
    description = args.description or ""
    tags = args.tags or ""
    
    lang = args.lang
    if not lang:
        lang = "en-US" if args.channel == "curiouscanine" else "pt-BR"

    lead_in = "▶️ Full video below: {url}" if lang.startswith("en") else "▶️ Vídeo completo abaixo / Full video below: {url}"

    if args.short:
        if "#shorts" not in title.lower():
            title = title.strip() + " #shorts"
        if "#shorts" not in description.lower():
            description = description.strip() + " #shorts"
        if args.full_url:
            description = f"{lead_in.format(url=args.full_url)}\n\n{description}"
            
    single_publish_at = args.publish_at
    if args.short and is_desfecho_channel(args.channel):
        from short_titles import valid_short_title, choose_short_title
        title = valid_short_title(title) or choose_short_title({}, 1)
        current_now = datetime.now(ZoneInfo("America/Sao_Paulo"))
        requested_dt = parse_publish_dt(single_publish_at)
        if not (args.privacy == "private" and not single_publish_at):
            try:
                occupied = channel_desfecho_short_times(yt) + local_desfecho_short_times()
            except Exception as e:
                print(f"Warning: could not read channel schedule; using saved state: {e}", file=sys.stderr)
                occupied = local_desfecho_short_times()
            valid_requested = (
                requested_dt is not None
                and requested_dt >= max(current_now + timedelta(minutes=10), DESFECHO_SHORTS_RESUME)
                and _avoid_quiet_hours(requested_dt, "desfecho") == requested_dt
                and all(abs(requested_dt - other) >= timedelta(hours=6) for other in occupied)
            )
            if not valid_requested:
                single_publish_at = plan_desfecho_shorts(current_now, occupied=occupied, count=1)[0]["publish_at"]

    result = upload_video(
        yt,
        file=args.file,
        title=title,
        description=description,
        tags=tags,
        category_id=args.category,
        privacy=args.privacy,
        thumbnail=args.thumbnail,
        lang=lang,
        contains_synthetic_media=contains_synthetic_media_for(args.channel),
        publish_at=single_publish_at,
    )
    
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("forced_private"):
        sys.exit(EXIT_FORCED_PRIVATE)
    sys.exit(EXIT_OK)

def load_episode_for_titles(outdir):
    try:
        return json.loads((Path(outdir) / "episode.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def normalize_desfecho_short(s, idx, fallback_ep):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from short_titles import valid_short_title, choose_short_title
    result = dict(s)
    title = valid_short_title(s.get("title"))
    result["title"] = title or choose_short_title(fallback_ep, idx)
    return result

def cmd_episode(args):
    schedule = args.schedule if hasattr(args, 'schedule') else True
    schedule_shorts_only = getattr(args, 'schedule_shorts_only', False)
    if schedule_shorts_only:
        schedule = True
    outdir = Path(args.outdir)
    meta_path = outdir / "meta.json"
    uploads_path = outdir / "uploads.json"
    
    if not meta_path.exists():
        raise FileNotFoundError(f"Missing {meta_path}")
        
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    is_canine_layout = "long" in meta and isinstance(meta["long"], dict)
    
    if is_canine_layout:
        long_info = meta["long"]
        video_file = resolve_path(outdir, long_info.get("file"))
        thumbnail_file = resolve_path(outdir, long_info.get("thumbnail") or long_info.get("thumb"))
        title = long_info.get("title")
        description = long_info.get("description", "")
        tags = long_info.get("tags", [])
        shorts_list = meta.get("shorts", [])
        lang = args.lang or long_info.get("language") or long_info.get("lang") or ("en-US" if args.channel == "curiouscanine" else "pt-BR")
    else:
        shorts_meta_path = outdir / "shorts" / "shorts_meta.json"
        if not shorts_meta_path.exists():
            raise FileNotFoundError(f"Missing {shorts_meta_path}")
        shorts_meta = json.loads(shorts_meta_path.read_text(encoding="utf-8"))
        
        video_file = resolve_path(outdir, meta.get("video"))
        thumbnail_file = resolve_path(outdir, meta.get("thumbnail"))
        title = meta.get("title")
        description = meta.get("description", "")
        tags = meta.get("tags", [])
        shorts_list = shorts_meta.get("shorts", [])
        lang = args.lang
        if not lang:
            lang = "en-US" if args.channel == "curiouscanine" else "pt-BR"

    lead_in = "▶️ Full video below: {url}" if lang.startswith("en") else "▶️ Vídeo completo abaixo / Full video below: {url}"
    
    desfecho = is_desfecho_channel(args.channel)
    if desfecho:
        shorts_list = shorts_list[:2]
        _now = datetime.now(ZoneInfo("America/Sao_Paulo"))
        if _now.date() < DESFECHO_SHORTS_RESUME.date():
            print("Desfecho Shorts paused until 2026-12-31; skipping Shorts for this episode.", flush=True)
            shorts_list = []
        shorts_list = [normalize_desfecho_short(s, i, {"title": title}) for i, s in enumerate(shorts_list, 1)]
        # Keep the two normalized titles distinct.
        if len(shorts_list) == 2 and shorts_list[0]["title"] == shorts_list[1]["title"]:
            from short_titles import choose_short_title
            shorts_list[1]["title"] = choose_short_title(load_episode_for_titles(outdir), 2, exclude=[shorts_list[0]["title"]])
    plan = plan_publish_times(args.channel, occupied=local_desfecho_short_times()) if schedule and desfecho else (plan_publish_times(args.channel) if schedule else None)

    if args.dry_run:
        print(f"[DRY-RUN] Validating files for episode in {outdir}")
        if not video_file or not Path(video_file).exists():
            raise FileNotFoundError(f"Full video file not found: {video_file}")
        if thumbnail_file and not Path(thumbnail_file).exists():
            raise FileNotFoundError(f"Thumbnail file not found: {thumbnail_file}")
        print(f"Planned Full Video Title: {title[:100] if title else ''}")
        print(f"Planned Full Video Description (first line): {description.splitlines()[0] if description else ''}")
        print(f"Planned Full Video Tags: {tags}")
        print(f"Planned Full Video Thumbnail: {thumbnail_file}")
        
        if is_canine_layout:
            long_info = meta["long"]
            playlist_title = long_info.get("playlist")
            if playlist_title:
                print(f"Planned Playlist: {playlist_title}")
            pinned_comment = meta.get("pinned_comment") or long_info.get("pinned_comment")
            if pinned_comment:
                print(f"Planned Pinned Comment (first 80 chars): {pinned_comment[:80]}")
        
        if plan:
            print(f"Scheduling Channel: {plan['channel']}")
            long_p = plan["long"]
            if long_p["scheduled"]:
                print(f"  Long Video Publish Time: {long_p['publish_dt']} (RFC3339: {long_p['publish_at']})")
            else:
                print(f"  Long Video: Immediate public (slot passed or too soon)")
        else:
            print(f"  Scheduling: disabled (--no-schedule)")
        
        for idx, s in enumerate(shorts_list, 1):
            s_file = resolve_path(outdir, s.get("file"))
            if not s_file or not s_file.exists():
                raise FileNotFoundError(f"Short video file {idx} not found: {s.get('file')}")
            s_title = ensure_shorts(s.get("title", f"Short {idx}"))
            
            s_desc = ensure_full_video_link(s.get("description", ""), "<FULL_URL>", lead_in)
            if "#shorts" not in s_desc.lower():
                s_desc = s_desc.strip() + " #shorts"
                
            print(f"  Short {idx} File: {s_file}")
            print(f"  Short {idx} Title: {s_title[:100]}")
            print(f"  Short {idx} Description (first line): {s_desc.splitlines()[0] if s_desc else ''}")
            if plan and idx - 1 < len(plan["shorts"]):
                sp_item = plan["shorts"][idx - 1]
                print(f"  Short {idx} Planned Publish Time: {sp_item['publish_dt']} (RFC3339: {sp_item['publish_at']})")
            
        token_ok = False
        try:
            resolved_token_path = args.token
            if not resolved_token_path:
                resolved_token_path = os.environ.get("YOUTUBE_TOKEN_PATH")
            if not resolved_token_path and args.channel:
                if args.channel == "curiouscanine":
                    resolved_token_path = os.path.expanduser("~/.secrets/curiouscanine-youtube-token.json")
                else:
                    resolved_token_path = os.path.expanduser("~/.secrets/desfecho-youtube-token.json")
            if not resolved_token_path:
                resolved_token_path = os.path.expanduser("~/.secrets/desfecho-youtube-token.json")
            else:
                resolved_token_path = os.path.expanduser(resolved_token_path)

            if os.path.exists(resolved_token_path):
                creds = Credentials.from_authorized_user_file(resolved_token_path)
                if creds:
                    if creds.expired and creds.refresh_token:
                        try:
                            creds.refresh(Request())
                            fd = os.open(resolved_token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                            with os.fdopen(fd, "w") as f:
                                f.write(creds.to_json())
                            token_ok = True
                        except Exception:
                            token_ok = False
                    else:
                        token_ok = True
        except Exception:
            token_ok = False
        print(f"token_ok {'true' if token_ok else 'false'}")
        sys.exit(EXIT_OK)
        
    uploads_data = {}
    if uploads_path.exists():
        try:
            uploads_data = json.loads(uploads_path.read_text(encoding="utf-8"))
        except Exception:
            uploads_data = {}
            
    if "shorts" not in uploads_data:
        uploads_data["shorts"] = {}
        
    creds = get_credentials(token_path=args.token, channel=args.channel)
    yt = build("youtube", "v3", credentials=creds)

    try:
        post_pending_link_comments(yt, args.channel, lang)
    except Exception as e:
        print(f"Warning: pending link comments catch-up failed: {e}", file=sys.stderr)
    
    full_publish_at = None
    if plan and plan["long"]["scheduled"] and not schedule_shorts_only:
        full_publish_at = plan["long"]["publish_at"]

    category_id = "15" if args.channel == "curiouscanine" else "24"

    if "full" in uploads_data and uploads_data["full"].get("id"):
        print("Resuming: Full video already uploaded.", flush=True)
        full_result = uploads_data["full"]
    else:
        print("Uploading full episode video...", flush=True)
        full_result = upload_video(
            yt,
            file=str(video_file),
            title=title,
            description=description,
            tags=tags,
            category_id=category_id,
            privacy=args.privacy,
            thumbnail=str(thumbnail_file) if thumbnail_file else None,
            lang=lang,
            contains_synthetic_media=contains_synthetic_media_for(args.channel),
            publish_at=full_publish_at,
        )
        uploads_data["full"] = full_result
        uploads_path.write_text(json.dumps(uploads_data, ensure_ascii=False, indent=2), encoding="utf-8")
        
    full_url = full_result["url"]
    full_id = full_result["id"]

    if is_canine_layout:
        long_info = meta["long"]
        playlist_title = long_info.get("playlist")
        if playlist_title and not uploads_data["full"].get("playlist"):
            try:
                playlist_id = None
                target_title = playlist_title.strip().lower()
                request = yt.playlists().list(part="snippet", mine=True, maxResults=50)
                while request:
                    response = request.execute()
                    for item in response.get("items", []):
                        if item.get("snippet", {}).get("title", "").strip().lower() == target_title:
                            playlist_id = item.get("id")
                            break
                    if playlist_id:
                        break
                    request = yt.playlists().list_next(request, response)

                if not playlist_id:
                    pl_body = {
                        "snippet": {"title": playlist_title},
                        "status": {"privacyStatus": "public"}
                    }
                    pl_res = yt.playlists().insert(part="snippet,status", body=pl_body).execute()
                    playlist_id = pl_res.get("id")

                item_body = {
                    "snippet": {
                        "playlistId": playlist_id,
                        "resourceId": {
                            "kind": "youtube#video",
                            "videoId": full_id
                        }
                    }
                }
                item_res = yt.playlistItems().insert(part="snippet", body=item_body).execute()
                item_id = item_res.get("id")

                uploads_data["full"]["playlist"] = {
                    "id": playlist_id,
                    "title": playlist_title,
                    "item_id": item_id
                }
                uploads_path.write_text(json.dumps(uploads_data, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as e:
                print(f"Warning: Failed to add video to playlist: {e}", file=sys.stderr)

        pinned_comment = meta.get("pinned_comment") or long_info.get("pinned_comment")
        if pinned_comment and not uploads_data["full"].get("comment"):
            try:
                comment_body = {
                    "snippet": {
                        "videoId": full_id,
                        "topLevelComment": {
                            "snippet": {
                                "textOriginal": pinned_comment
                            }
                        }
                    }
                }
                comment_res = yt.commentThreads().insert(part="snippet", body=comment_body).execute()
                thread_id = comment_res.get("id")
                uploads_data["full"]["comment"] = {"id": thread_id}
                uploads_path.write_text(json.dumps(uploads_data, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as e:
                print(f"Warning: Failed to post pinned comment: {e}", file=sys.stderr)
    
    desfecho_occupied = []
    desfecho_previous = None
    if desfecho:
        def collect_desfecho_times():
            try:
                actual = channel_desfecho_short_times(yt)
            except Exception as e:
                print(f"Warning: could not read channel schedule; using saved state: {e}", file=sys.stderr)
                return local_desfecho_short_times()
            else:
                # Current episode may not yet be committed to state.
                current = []
                for entry in uploads_data.get("shorts", {}).values():
                    if isinstance(entry, dict):
                        dt = parse_publish_dt(entry.get("publishAt") or entry.get("publish_at"))
                        if dt:
                            current.append(dt)
                # Combine to preserve spacing even if an upload is not yet listed.
                return actual + current + local_desfecho_short_times()

        desfecho_occupied = collect_desfecho_times()
        pending_count = sum(
            1 for s in shorts_list
            if resolve_path(outdir, s.get("file")) and
            not uploads_data["shorts"].get(str(resolve_path(outdir, s.get("file"))), {}).get("id")
        )
        desfecho_pending_plan = plan_desfecho_shorts(
            datetime.now(ZoneInfo("America/Sao_Paulo")),
            occupied=desfecho_occupied, count=pending_count
        )

    for idx, s in enumerate(shorts_list, 1):
        s_file = resolve_path(outdir, s.get("file"))
        if not s_file:
            continue
        s_file_str = str(s_file)
        
        if s_file_str in uploads_data["shorts"] and uploads_data["shorts"][s_file_str].get("id"):
            print(f"Resuming: Short {idx} ({s_file_str}) already uploaded.", flush=True)
            continue
            
        print(f"Uploading short {idx}: {s_file_str}...", flush=True)
        s_title = ensure_shorts(s.get("title", f"Short {idx}"))
        
        s_desc = ensure_full_video_link(s.get("description", ""), full_url, lead_in)
            
        if "#shorts" not in s_desc.lower():
            s_desc = s_desc.strip() + " #shorts"
            
        short_publish_at = None
        if plan and idx - 1 < len(plan["shorts"]):
            short_publish_at = plan["shorts"][idx - 1]["publish_at"]

        if desfecho:
            if not schedule and args.privacy == "private":
                short_publish_at = None
            else:
                current_now = datetime.now(ZoneInfo("America/Sao_Paulo"))
                planned = desfecho_pending_plan.pop(0) if desfecho_pending_plan else None
                candidate = parse_publish_dt(planned["publish_at"]) if planned else None
                too_close = candidate is not None and any(
                    abs(candidate - other) < timedelta(hours=6) for other in desfecho_occupied
                )
                if candidate is None or candidate < current_now + timedelta(minutes=2) or candidate < DESFECHO_SHORTS_RESUME or too_close:
                    candidate_plan = plan_desfecho_shorts(current_now, occupied=desfecho_occupied, count=1, previous=desfecho_previous)
                    candidate = parse_publish_dt(candidate_plan[0]["publish_at"])
                short_publish_at = candidate.isoformat()
                desfecho_occupied.append(candidate)
                desfecho_previous = candidate
            
        s_result = upload_video(
            yt,
            file=s_file_str,
            title=s_title,
            description=s_desc,
            tags=tags,
            category_id=category_id,
            privacy=args.privacy,
            thumbnail=None,
            lang=lang,
            contains_synthetic_media=contains_synthetic_media_for(args.channel),
            publish_at=short_publish_at,
        )
        s_result["full_url"] = full_url
        thread_id = post_link_comment(yt, s_result["id"], link_comment_text(lang, full_url), channel=args.channel or "desfecho")
        if thread_id:
            s_result["link_comment"] = {"id": thread_id}
        else:
            s_result["link_comment_pending"] = True
        uploads_data["shorts"][s_file_str] = s_result
        uploads_path.write_text(json.dumps(uploads_data, ensure_ascii=False, indent=2), encoding="utf-8")
        
    forced_private_ids = []
    has_forced_private = False
    
    if uploads_data.get("full", {}).get("forced_private"):
        has_forced_private = True
        forced_private_ids.append(uploads_data["full"]["id"])
        
    for s_file_str, s_res in uploads_data.get("shorts", {}).items():
        if s_res.get("forced_private"):
            has_forced_private = True
            forced_private_ids.append(s_res["id"])
            
    if forced_private_ids:
        uploads_data["forced_private"] = forced_private_ids
        uploads_path.write_text(json.dumps(uploads_data, ensure_ascii=False, indent=2), encoding="utf-8")
        
    print("Upload summary:")
    print(json.dumps(uploads_data, ensure_ascii=False, indent=2))
    
    if has_forced_private:
        sys.exit(EXIT_FORCED_PRIVATE)
    sys.exit(EXIT_OK)

def cmd_schedule(args):
    plan = plan_publish_times(args.channel, now=args.now)
    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        print(f"Channel: {plan['channel']}")
        print(f"Now: {plan['now']}")
        long_p = plan['long']
        if long_p['scheduled']:
            print(f"Long Video: SCHEDULED -> {long_p['publish_at']}")
        else:
            print(f"Long Video: IMMEDIATE (no publishAt)")
        for s in plan['shorts']:
            print(f"Short {s['index']}: SCHEDULED -> {s['publish_at']} (template: {s['template_slot']})")
    sys.exit(EXIT_OK)

def main():
    parser = argparse.ArgumentParser(description="YouTube Uploader Script")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_channel_args(sp):
        sp.add_argument("--token", help="Path to YouTube token JSON file (or env YOUTUBE_TOKEN_PATH)")
        sp.add_argument("--channel", choices=["desfecho", "curiouscanine"], help="Target YouTube channel")
        sp.add_argument("--lang", help="Default language (e.g. pt-BR, en-US)")

    p_video = subparsers.add_parser("video", help="Upload a single video")
    p_video.add_argument("file", help="Path to video file")
    p_video.add_argument("--title", required=True, help="Video title")
    p_video.add_argument("--description", default="", help="Video description")
    p_video.add_argument("--tags", default="", help="Tags (comma-separated)")
    p_video.add_argument("--category", default="24", help="YouTube category ID")
    p_video.add_argument("--privacy", default="public", help="Privacy status")
    p_video.add_argument("--thumbnail", help="Path to thumbnail image")
    p_video.add_argument("--short", action="store_true", help="Format as YouTube Short")
    p_video.add_argument("--full-url", help="Full video URL")
    p_video.add_argument("--publish-at", help="RFC 3339 publish timestamp for scheduling")
    add_channel_args(p_video)

    p_ep = subparsers.add_parser("episode", help="Upload episode and shorts from OUTDIR")
    p_ep.add_argument("outdir", help="Output directory path")
    p_ep.add_argument("--dry-run", action="store_true", help="Dry run validation")
    p_ep.add_argument("--privacy", default="public", help="Privacy status")
    p_ep.add_argument("--schedule", dest="schedule", action="store_true", default=True, help="Enable staggered scheduling (default)")
    p_ep.add_argument("--no-schedule", dest="schedule", action="store_false", help="Disable scheduling, upload immediately")
    p_ep.add_argument("--schedule-shorts-only", action="store_true", help="Schedule shorts only, publish long video immediately")
    add_channel_args(p_ep)

    p_sch = subparsers.add_parser("schedule", help="Print planned publish times for a channel")
    p_sch.add_argument("--now", help="ISO format datetime for 'now' (default current time)")
    p_sch.add_argument("--json", action="store_true", help="Output as JSON")
    add_channel_args(p_sch)
    
    args = parser.parse_args()
    
    try:
        if args.command == "video":
            cmd_video(args)
        elif args.command == "episode":
            cmd_episode(args)
        elif args.command == "schedule":
            cmd_schedule(args)
    except SystemExit as e:
        sys.exit(e.code)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(EXIT_ERROR)

if __name__ == "__main__":
    main()
