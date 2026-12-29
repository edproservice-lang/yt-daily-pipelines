#!/usr/bin/env python3
"""Post the Curious Canine pinned comment and Shorts link comments.

Runs twice a day from curiouscanine-comment.yml with the day's state dir.
Besides the pinned comment on the long video, it posts the channel comment
carrying the full-video link on each Short that is already public (Shorts
are uploaded scheduled/private, so at upload time the comment usually has
to wait; yt_upload.py marks those link_comment_pending). Scans the given
state dir plus the two previous date dirs so yesterday's late Shorts are
covered too. The Shorts 'related video' chip itself cannot be set through
the Data API (Studio/app only), so description link + this comment are the
API-side link.
"""
import os
import sys
import json
import argparse
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from google.auth.transport.requests import Request

def log(msg):
    print(f"[post_comment] {msg}")

def is_public(youtube, video_id):
    resp = youtube.videos().list(part="status", id=video_id).execute()
    items = resp.get("items", [])
    if not items:
        log(f"Video {video_id} not found on YouTube.")
        return False
    privacy_status = items[0].get("status", {}).get("privacyStatus")
    log(f"Video {video_id} privacy status: {privacy_status}")
    return privacy_status == "public"

def post_comment(youtube, video_id, text):
    body = {
        "snippet": {
            "videoId": video_id,
            "topLevelComment": {"snippet": {"textOriginal": text}},
        }
    }
    resp = youtube.commentThreads().insert(part="snippet", body=body).execute()
    return resp.get("id")

def process_state_dir(youtube, state_dir):
    uploads_path = state_dir / "uploads.json"
    meta_path = state_dir / "meta.json"
    if not uploads_path.exists():
        log(f"{uploads_path} not found. Skipping.")
        return
    try:
        uploads = json.loads(uploads_path.read_text())
    except Exception as e:
        log(f"Error reading {uploads_path}: {e}")
        return
    meta = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text())
        except Exception:
            meta = {}

    changed = False
    full_upload = uploads.get("full", {})
    video_id = full_upload.get("id")
    full_url = full_upload.get("url")
    pinned_comment = meta.get("pinned_comment")

    if video_id and pinned_comment and "comment" not in full_upload:
        if is_public(youtube, video_id):
            thread_id = post_comment(youtube, video_id, pinned_comment)
            if thread_id:
                full_upload["comment"] = {"id": thread_id}
                uploads["full"] = full_upload
                changed = True
                log(f"Successfully posted pinned comment! Thread ID: {thread_id}")
        else:
            log("Full video is not public yet. Pinned comment waits.")

    if full_url:
        now = datetime.now(ZoneInfo("UTC"))
        for entry in (uploads.get("shorts") or {}).values():
            if not isinstance(entry, dict) or not entry.get("id") or entry.get("link_comment"):
                continue
            publish_at = entry.get("publishAt") or entry.get("publish_at")
            if publish_at:
                try:
                    if datetime.fromisoformat(str(publish_at).replace("Z", "+00:00")) > now:
                        continue
                except ValueError:
                    pass
            if not is_public(youtube, entry["id"]):
                continue
            text = f"▶️ Watch the full video here: {entry.get('full_url') or full_url}"
            thread_id = post_comment(youtube, entry["id"], text)
            if thread_id:
                entry["link_comment"] = {"id": thread_id}
                entry.pop("link_comment_pending", None)
                changed = True
                log(f"Link comment posted on Short {entry['id']}: {thread_id}")

    if changed:
        uploads_path.write_text(json.dumps(uploads, indent=2))

def main():
    parser = argparse.ArgumentParser(description="Post pinned/link comments to YouTube videos if public")
    parser.add_argument("state_dir", help="State directory containing uploads.json and meta.json")
    parser.add_argument("--channel", default="curiouscanine", help="Channel name")
    args = parser.parse_args()

    state_dir = Path(args.state_dir)
    if not state_dir.exists() and not state_dir.parent.exists():
        log("State dir and parent not found. Nothing to do.")
        sys.exit(0)

    token_path = os.path.expanduser("~/.secrets/curiouscanine-youtube-token.json")
    if not os.path.exists(token_path):
        log(f"YouTube token file not found at {token_path}. Cannot post comment.")
        sys.exit(0)

    try:
        creds = Credentials.from_authorized_user_file(token_path)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        youtube = build("youtube", "v3", credentials=creds)

        # Given date dir first (if present), then the most recent sibling date dirs (late Shorts).
        dirs = [state_dir] if state_dir.exists() else []
        siblings = sorted(
            [d for d in state_dir.parent.iterdir() if d.is_dir() and d != state_dir],
            reverse=True,
        )[:(2 if dirs else 3)]
        dirs.extend(siblings)
        if not dirs:
            log("No state dirs found to process.")
            sys.exit(0)
        for d in dirs:
            process_state_dir(youtube, d)
    except Exception as e:
        log(f"API error while posting comments: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
